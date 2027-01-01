from collections.abc import Mapping
from decimal import Decimal

from rest_framework import serializers

from ingredients.models import Ingredient
from ingredients.usda import SOURCE
from recipes.models import RecipeIngredient

from .models import InventoryItem, StorageLocation


class StrictFields(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping) and set(data) - self.fields.keys():
            raise serializers.ValidationError({"detail": "Unknown or protected field."})
        return super().to_internal_value(data)


class ItemInput(StrictFields):
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    storage_location = serializers.ChoiceField(choices=StorageLocation, required=False)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal(0),
                                        required=False, allow_null=True)
    unit = serializers.ChoiceField(choices=RecipeIngredient.Unit, required=False, allow_blank=True)
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Supply at least one field.")
        quantity = data.get("quantity", getattr(self.instance, "quantity", None))
        unit = data.get("unit", getattr(self.instance, "unit", ""))
        if quantity is not None and not unit:
            raise serializers.ValidationError({"unit": "Choose a unit for a known quantity."})
        return data


class BulkInput(StrictFields):
    items = ItemInput(many=True, allow_empty=False, max_length=100)


def check_ingredients(items, current=None):
    # Called inside the write transaction. Lock shared IDs in a consistent order.
    ids = [item.get("ingredient_id", getattr(current, "ingredient_id", None)) for item in items]
    foods = Ingredient.objects.select_for_update(of=("self",), no_key=True).filter(
        pk__in=ids, is_active=True).order_by("pk").values_list(
            "pk", "nutrition__source_name", "nutrition__source_food_id")
    sources = {pk: (name, ref) for pk, name, ref in foods}
    errors = {}
    for index, (pk, item) in enumerate(zip(ids, items)):
        if pk not in sources:
            errors[index] = {"ingredient_id": "Unknown or inactive ingredient."}
        elif item.get("unit", getattr(current, "unit", "")) == "large_egg" and sources[pk] != (SOURCE, "171287"):
            errors[index] = {"unit": "large_egg requires FDC 171287."}
    if errors:
        raise serializers.ValidationError({"items": errors} if current is None and len(items) > 1 else errors[0])


class ItemOutput(serializers.ModelSerializer):
    ingredient_name = serializers.CharField(source="ingredient.display_name")
    category = serializers.CharField(source="ingredient.category.slug", allow_null=True)
    quantity_known = serializers.SerializerMethodField()

    def get_quantity_known(self, item):
        return item.quantity is not None

    class Meta:
        model = InventoryItem
        fields = ("id", "ingredient_id", "ingredient_name", "category", "storage_location",
                  "quantity", "quantity_known", "unit", "note", "source", "added_at", "updated_at")
        read_only_fields = fields


class ListParams(StrictFields):
    search = serializers.CharField(max_length=255, required=False, allow_blank=True)
    category = serializers.SlugField(max_length=100, required=False)
    storage_location = serializers.ChoiceField(choices=StorageLocation, required=False)
    quantity_known = serializers.BooleanField(required=False)
    ordering = serializers.ChoiceField(choices=["name", "-name", "added_at", "-added_at"], required=False)
    page = serializers.RegexField(r"^(?:[1-9][0-9]{0,8}|last)$", required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False)
    lang = serializers.ChoiceField(choices=["tr", "en"], required=False)
    format = serializers.CharField(max_length=12, required=False)
