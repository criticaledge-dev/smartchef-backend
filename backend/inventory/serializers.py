from collections.abc import Mapping
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from ingredients.localization import language
from ingredients.models import Ingredient
from ingredients.usda import SOURCE
from recipes.models import RecipeIngredient

from .expiration import STATUSES, evaluate_date, local_day, preferences, today_for
from .models import ExpirationSource, ExpirationType, InventoryItem, MovementType, StockMovement, StockThreshold, StorageLocation, UnitSystem


class StrictFields(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, Mapping) and set(data) - self.fields.keys():
            raise serializers.ValidationError({"detail": "Unknown or protected field."})
        return super().to_internal_value(data)


class ItemInput(StrictFields):
    purchased_date = serializers.DateField(required=False, allow_null=True)
    opened_date = serializers.DateField(required=False, allow_null=True)
    expiration_date = serializers.DateField(required=False, allow_null=True)
    expiration_type = serializers.ChoiceField(choices=ExpirationType, required=False)
    expiration_date_source = serializers.ChoiceField(choices=ExpirationSource, required=False)
    manufacturer_storage_instructions = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    storage_location = serializers.ChoiceField(choices=StorageLocation, required=False)
    quantity = serializers.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal(0),
                                        required=False, allow_null=True)
    unit = serializers.ChoiceField(choices=RecipeIngredient.Unit, required=False, allow_blank=True)
    unit_system = serializers.ChoiceField(choices=UnitSystem, required=False, allow_blank=True)
    note = serializers.CharField(max_length=1000, required=False, allow_blank=True)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Supply at least one field.")
        if self.instance and data.get("ingredient_id", self.instance.ingredient_id) != self.instance.ingredient_id:
            # Never silently transfer the old food's dates or storage guidance to its replacement.
            for key in ("purchased_date", "opened_date", "expiration_date", "expiration_type",
                        "expiration_date_source", "manufacturer_storage_instructions"):
                data.setdefault(key, InventoryItem._meta.get_field(key).get_default())
        bought = data.get("purchased_date", getattr(self.instance, "purchased_date", None))
        opened = data.get("opened_date", getattr(self.instance, "opened_date", None))
        for field in ("purchased_date", "opened_date"):
            if data.get(field):
                request = self.context.get("request")
                today = today_for(request) if request else local_day(preferences(self.instance.user))
                if data[field] > today:
                    raise serializers.ValidationError({field: "Future purchase/opening dates are invalid."})
        if bought and opened and bought > opened:
            raise serializers.ValidationError({"opened_date": "Cannot precede purchase."})
        if "expiration_date" in data and data["expiration_date"] != getattr(self.instance, "expiration_date", None):
            data.setdefault("expiration_date_source", ExpirationSource.UNKNOWN)
        quantity = data.get("quantity", getattr(self.instance, "quantity", None))
        unit = data.get("unit", getattr(self.instance, "unit", ""))
        if data.get("unit_system") and not unit:
            raise serializers.ValidationError({"unit_system": "Choose a unit first."})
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
    ingredient_name = serializers.CharField(source="localized_name")
    category = serializers.CharField(source="ingredient.category.slug", allow_null=True)
    quantity_known = serializers.SerializerMethodField()

    def to_representation(self, instance):
        result = super().to_representation(instance)
        request = self.context["request"]
        result.update(evaluate_date(instance, today_for(request), language(request)))
        return result

    def get_quantity_known(self, item):
        return item.quantity is not None

    class Meta:
        model = InventoryItem
        fields = ("id", "ingredient_id", "ingredient_name", "category", "storage_location",
                  "purchased_date", "opened_date", "expiration_date", "expiration_type",
                  "expiration_date_source", "manufacturer_storage_instructions",
                  "quantity", "quantity_known", "unit", "unit_system", "note", "source", "added_at", "updated_at")
        read_only_fields = fields


class ListParams(StrictFields):
    expiration_type = serializers.ChoiceField(choices=ExpirationType, required=False)
    expiration_status = serializers.ChoiceField(choices=STATUSES, required=False)
    search = serializers.CharField(max_length=255, required=False, allow_blank=True)
    category = serializers.SlugField(max_length=100, required=False)
    storage_location = serializers.ChoiceField(choices=StorageLocation, required=False)
    quantity_known = serializers.BooleanField(required=False)
    ordering = serializers.ChoiceField(choices=["name", "-name", "added_at", "-added_at"], required=False)
    page = serializers.RegexField(r"^(?:[1-9][0-9]{0,8}|last)$", required=False)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False)
    lang = serializers.ChoiceField(choices=["tr", "en"], required=False)
    format = serializers.CharField(max_length=12, required=False)


class MovementInput(StrictFields):
    movement_type = serializers.ChoiceField(choices=[code for code in MovementType.values
                                                    if code not in (MovementType.INITIAL, MovementType.REMOVAL)])
    quantity = serializers.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal(0),
                                        required=False, allow_null=True)
    unit = serializers.ChoiceField(choices=RecipeIngredient.Unit, required=False)
    unit_system = serializers.ChoiceField(choices=UnitSystem, required=False)
    description = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    occurred_at = serializers.DateTimeField(required=False)

    def validate_occurred_at(self, value):
        if value > timezone.now():
            raise serializers.ValidationError("Future stock movements are not allowed.")
        return value

    def validate(self, data):
        kind = data["movement_type"]
        quantity = data.get("quantity")
        if kind == MovementType.UNIT_CONVERSION:
            if not data.get("unit") or "quantity" in data:
                raise serializers.ValidationError("Supply the target unit without a quantity.")
        elif "quantity" not in data or (quantity is None and kind != MovementType.ADJUSTMENT):
            raise serializers.ValidationError({"quantity": "A quantity is required."})
        elif kind in (MovementType.PURCHASE, MovementType.CONSUMPTION, MovementType.WASTE) and not quantity:
            raise serializers.ValidationError({"quantity": "A positive amount is required."})
        return data


class MovementOutput(serializers.ModelSerializer):
    inventory_item_id = serializers.UUIDField(source="lot_id", read_only=True)

    class Meta:
        model = StockMovement
        fields = ("id", "inventory_item_id", "ingredient_id", "ingredient_name", "storage_location",
                  "movement_type", "quantity", "unit", "unit_system", "previous_quantity", "previous_unit",
                  "previous_unit_system", "new_quantity", "new_unit", "new_unit_system", "description",
                  "conversion", "source", "occurred_at", "created_at")
        read_only_fields = fields


class HistoryParams(StrictFields):
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    movement_type = serializers.ChoiceField(choices=MovementType, required=False)
    start_date = serializers.DateField(required=False)
    end_date = serializers.DateField(required=False)
    page = ListParams().fields["page"]
    page_size = ListParams().fields["page_size"]
    format = serializers.CharField(required=False)

    def validate(self, attrs):
        from datetime import date

        if attrs.get("start_date", date.min) > attrs.get("end_date", date.max):
            raise serializers.ValidationError("Invalid date range.")
        return attrs


class SummaryParams(StrictFields):
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    lang = ListParams().fields["lang"]
    page = ListParams().fields["page"]
    page_size = ListParams().fields["page_size"]
    format = serializers.CharField(required=False)


class ThresholdInput(StrictFields):
    quantity = serializers.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal(0))
    unit = serializers.ChoiceField(choices=RecipeIngredient.Unit)
    unit_system = serializers.ChoiceField(choices=UnitSystem, default="")

    def validate(self, data):
        from .conversion import system_for

        system_for(data["unit"], data["unit_system"])
        return data


class ThresholdOutput(serializers.ModelSerializer):
    class Meta:
        model = StockThreshold
        fields = ("ingredient_id", "quantity", "unit", "unit_system")
        read_only_fields = fields
