from decimal import Decimal

from django.db import transaction
from rest_framework import serializers

from ingredients.localization import state_label
from ingredients.models import Ingredient
from profiles.models import Equipment

from .models import Recipe, RecipeIngredient, RecipeStep


class StrictInput(serializers.ModelSerializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            if set(data) - set(self.fields):
                raise serializers.ValidationError({"non_field_errors": ["Unknown or protected field."]})
            # PATCH replaces each supplied collection, so its individual rows must be complete.
            if self.parent is not None:
                missing = {key: "Required." for key, field in self.fields.items()
                           if field.required and key not in data}
                if missing:
                    raise serializers.ValidationError(missing)
        return super().to_internal_value(data)


class LineInput(StrictInput):
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)

    class Meta:
        model = RecipeIngredient
        fields = ("position", "ingredient_id", "quantity", "unit", "grams", "optional", "note", "group")
        validators = []

    def validate(self, attrs):
        if attrs["unit"] in ("mg", "kg") and attrs.get("grams") is not None:
            if attrs["quantity"] * {"mg": Decimal("0.001"), "kg": 1000}[attrs["unit"]] != attrs["grams"]:
                raise serializers.ValidationError({"grams": "Inconsistent mass."})
        if attrs["unit"] == "g":
            if attrs.get("grams") not in (None, attrs["quantity"]):
                raise serializers.ValidationError({"grams": "Must equal quantity for grams."})
            attrs["grams"] = attrs["quantity"]
        return attrs


class StepInput(StrictInput):
    ingredient_positions = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False)

    class Meta:
        model = RecipeStep
        fields = ("position", "instruction_tr", "instruction_en", "duration_minutes", "temperature_c",
                  "image_url", "ingredient_positions")
        validators = []


def unique(items, field):
    if len(set(items)) != len(items):
        raise serializers.ValidationError({field: "Duplicate value or position."})


class RecipeInput(StrictInput):
    default_servings = serializers.IntegerField(min_value=1, max_value=20, required=False)
    ingredients = LineInput(many=True, allow_empty=False)
    steps = StepInput(many=True, allow_empty=False)
    equipment = serializers.ListField(child=serializers.SlugField(max_length=50), required=False)

    class Meta:
        model = Recipe
        fields = ("name_tr", "name_en", "description_tr", "description_en", "prep_minutes", "cook_minutes",
                  "difficulty", "default_servings", "cuisine", "meal_types", "categories", "tags", "equipment",
                  "image_url", "source", "source_url", "license", "ingredients", "steps")

    def validate(self, attrs):
        for field in ("equipment", "meal_types", "categories", "tags"):
            unique(attrs.get(field, []), field)
        if "equipment" in attrs and Equipment.objects.filter(pk__in=attrs["equipment"]).count() != len(attrs["equipment"]):
            raise serializers.ValidationError({"equipment": "Unknown equipment."})
        if not sum(attrs.get(field, getattr(self.instance, field, 0)) for field in ("prep_minutes", "cook_minutes")):
            raise serializers.ValidationError({"prep_minutes": "Total duration must be positive."})

        if "ingredients" in attrs:
            from ingredients.usda import SOURCE
            eggs = {line["ingredient_id"] for line in attrs["ingredients"] if line["unit"] == "large_egg"}
            if eggs and not eggs.issubset(Ingredient.objects.filter(
                nutrition__source_name=SOURCE, nutrition__source_food_id="171287"
            ).values_list("pk", flat=True)):
                raise serializers.ValidationError({"ingredients": "large_egg requires FDC 171287."})
            lines = attrs["ingredients"]
            unique([line["position"] for line in lines], "ingredients")
            current = {line["position"]: line["ingredient_id"] for line in lines}
            ids = set(current.values())
            if Ingredient.objects.filter(pk__in=ids, is_active=True).count() != len(ids):
                raise serializers.ValidationError({"ingredients": "Unknown or inactive ingredient."})
            if "steps" not in attrs:
                previous = dict(self.instance.ingredients.values_list("position", "ingredient_id"))
                linked = self.instance.steps.values_list("ingredients__position", flat=True)
                if any(pos and previous[pos] != current.get(pos) for pos in linked):
                    raise serializers.ValidationError({"steps": "Replace steps when changing a referenced line."})
        elif "steps" in attrs:
            current = set(self.instance.ingredients.values_list("position", flat=True))
        if "steps" in attrs:
            unique([step["position"] for step in attrs["steps"]], "steps")
            for step in attrs["steps"]:
                refs = step.get("ingredient_positions", [])
                unique(refs, "ingredient_positions")
                if not set(refs).issubset(current):
                    raise serializers.ValidationError({"steps": "Unknown ingredient position."})
        return attrs

    @transaction.atomic
    def create(self, validated_data):
        return self.update(Recipe(), validated_data)

    @transaction.atomic
    def update(self, instance, validated_data):
        lines = validated_data.pop("ingredients", None)
        steps = validated_data.pop("steps", None)
        equipment = validated_data.pop("equipment", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        if equipment is not None:
            instance.equipment.set(equipment)
        if steps is not None:
            instance.steps.all().delete()
        if lines is not None:
            # Replacing lines cascades through the join table. Preserve omitted step links.
            links = list(instance.steps.values_list("pk", "ingredients__position")) if steps is None else []
            instance.ingredients.all().delete()
            RecipeIngredient.objects.bulk_create([RecipeIngredient(recipe=instance, **row) for row in lines])
        if lines is not None or steps is not None:
            by_position = dict(instance.ingredients.values_list("position", "pk"))
            if steps is not None:
                links = []
                for row in steps:
                    positions = row.pop("ingredient_positions", [])
                    step = instance.steps.create(**row)
                    links.extend((step.pk, pos) for pos in positions)
            through = RecipeStep.ingredients.through
            through.objects.bulk_create([
                through(recipestep_id=step_id, recipeingredient_id=by_position[pos])
                for step_id, pos in links if pos is not None
            ])
        return instance


class Summary(serializers.ModelSerializer):
    is_favorite = serializers.BooleanField(read_only=True)
    my_rating = serializers.IntegerField(read_only=True, allow_null=True)
    average_rating = serializers.FloatField(read_only=True, allow_null=True)
    rating_count = serializers.IntegerField(read_only=True)
    recommendation_preference = serializers.CharField(read_only=True)
    times_cooked = serializers.IntegerField(read_only=True)
    last_cooked_at = serializers.DateTimeField(read_only=True, allow_null=True)
    equipment = serializers.SlugRelatedField(many=True, slug_field="code", read_only=True)

    class Meta:
        model = Recipe
        fields = ("id", "name_tr", "name_en", "description_tr", "description_en", "prep_minutes", "cook_minutes",
                  "total_minutes", "difficulty", "default_servings", "cuisine", "meal_types", "categories", "tags",
                  "equipment", "image_url", "is_system", "is_favorite", "my_rating", "average_rating",
                  "rating_count", "recommendation_preference", "times_cooked", "last_cooked_at")

    def to_representation(self, instance):
        data = super().to_representation(instance)
        lang = self.context["lang"]
        data.update(name=data["name_" + lang], description=data["description_" + lang], language_code=lang)
        return data


class LineOutput(serializers.ModelSerializer):
    class Meta:
        model = RecipeIngredient
        fields = LineInput.Meta.fields

    def to_representation(self, instance):
        data = super().to_representation(instance)
        food = instance.ingredient
        names = {t.language_code: t.display_name for t in food.translations.all()}
        lang = self.context["lang"]
        data.update(name=names.get(lang) or names.get("en") or food.name, preparation_state=food.preparation_state,
                    localized_preparation_state=state_label(food.preparation_state, lang))
        return data


class StepOutput(serializers.ModelSerializer):
    class Meta:
        model = RecipeStep
        fields = StepInput.Meta.fields[:-1]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["instruction"] = data["instruction_" + self.context["lang"]]
        data["ingredient_positions"] = [line.position for line in instance.ingredients.all()]
        return data


class Detail(Summary):
    ingredients = LineOutput(many=True, read_only=True)
    steps = StepOutput(many=True, read_only=True)

    class Meta(Summary.Meta):
        fields = Summary.Meta.fields + ("creator", "source", "source_url", "license", "is_active",
                                        "created_at", "updated_at", "ingredients", "steps")
