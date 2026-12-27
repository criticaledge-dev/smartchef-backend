from rest_framework import serializers

from ingredients.models import Ingredient

from .dietary import CATALOGS, INGREDIENT_FIELDS, ingredient_lists
from .models import (
    DietaryPreferences, DietMode, DietType, IngredientPreference, SpecialDiet,
    SpecialDietSelection,
)


class DietSelectionSerializer(serializers.Serializer):
    code = serializers.ChoiceField(choices=SpecialDiet.choices)
    mode = serializers.ChoiceField(choices=DietMode.choices)

    def validate(self, attrs):
        # A PATCH replaces the entire list, so each entry still needs both keys.
        if set(attrs) != {"code", "mode"}:
            raise serializers.ValidationError("Both code and mode are required.")
        return attrs


class DietarySerializer(serializers.Serializer):
    diet_type = serializers.ChoiceField(choices=DietType.choices)
    special_diets = DietSelectionSerializer(many=True, required=False)
    created_at = serializers.DateTimeField(read_only=True)
    updated_at = serializers.DateTimeField(read_only=True)

    def get_fields(self):
        fields = super().get_fields()
        for name in CATALOGS:
            fields[name] = serializers.ListField(child=serializers.SlugField(), required=False)
        for name in INGREDIENT_FIELDS:
            fields[name] = serializers.ListField(
                child=serializers.IntegerField(min_value=1, max_value=2**63 - 1), required=False
            )
        return fields

    def to_representation(self, instance):
        return {
            "diet_type": instance.diet_type,
            "special_diets": self.fields["special_diets"].to_representation(instance.special_diets.all()),
            "created_at": self.fields["created_at"].to_representation(instance.created_at),
            "updated_at": self.fields["updated_at"].to_representation(instance.updated_at),
            **{name: list(getattr(instance, name).values_list("code", flat=True)) for name in CATALOGS},
            **ingredient_lists(instance),
        }

    def validate(self, attrs):
        if set(self.initial_data) - set(self.fields):
            raise serializers.ValidationError("Unknown fields or account assignment.")
        for field, values in attrs.items():
            if field == "diet_type":
                continue
            keys = [item["code"] for item in values] if field == "special_diets" else values
            if len(keys) != len(set(keys)):
                raise serializers.ValidationError({field: "Duplicate selection."})
            if field in CATALOGS and CATALOGS[field].objects.filter(pk__in=keys).count() != len(keys):
                raise serializers.ValidationError({field: "Unknown option."})

        if INGREDIENT_FIELDS.keys() & attrs.keys():
            current = ingredient_lists(self.instance)
            seen = set()
            for field in INGREDIENT_FIELDS:
                ids = set(attrs.get(field, current[field]))
                if seen & ids:
                    raise serializers.ValidationError({field: "Ingredient lists must not overlap."})
                if field in attrs and Ingredient.objects.filter(is_active=True, pk__in=ids).count() != len(ids):
                    raise serializers.ValidationError({field: "Unknown or inactive ingredient."})
                seen.update(ids)
        return attrs

    def create(self, validated_data):
        instance = DietaryPreferences.objects.create(
            user=validated_data["user"], diet_type=validated_data["diet_type"]
        )
        self.save_choices(instance, validated_data)
        return instance

    def update(self, instance, validated_data):
        instance.diet_type = validated_data.get("diet_type", instance.diet_type)
        instance.save(update_fields=["diet_type", "updated_at"])
        self.save_choices(instance, validated_data)
        return instance

    def save_choices(self, instance, data):
        for field in CATALOGS:
            if field in data:
                getattr(instance, field).set(data[field])
        if "special_diets" in data:
            instance.special_diets.all().delete()
            SpecialDietSelection.objects.bulk_create([
                SpecialDietSelection(preferences=instance, **item) for item in data["special_diets"]
            ])
        changed = {field: kind for field, kind in INGREDIENT_FIELDS.items() if field in data}
        if changed:
            # Clear all submitted groups first so an ingredient can move in one PATCH.
            instance.ingredient_choices.filter(kind__in=changed.values()).delete()
            IngredientPreference.objects.bulk_create([
                IngredientPreference(preferences=instance, kind=kind, ingredient_id=pk)
                for field, kind in changed.items() for pk in data[field]
            ])
