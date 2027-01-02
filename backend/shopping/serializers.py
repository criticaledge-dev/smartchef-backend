from decimal import Decimal

from rest_framework import serializers as s

from inventory.conversion import system_for
from inventory.models import ExpirationSource, ExpirationType, StorageLocation, UnitSystem
from inventory.serializers import StrictFields
from recipes.models import RecipeIngredient
from recipes.scaling import SYSTEMS

from .models import ShoppingList


def quantity(**kwargs):
    return s.DecimalField(max_digits=20, decimal_places=6, min_value=Decimal(0), required=False, **kwargs)


class ListInput(StrictFields):
    name = s.CharField(max_length=120)
    description = s.CharField(max_length=2000, required=False, allow_blank=True)
    status = s.ChoiceField(choices=ShoppingList.Status, required=False)


class ItemInput(StrictFields):
    ingredient_id = s.IntegerField(min_value=1, max_value=2**63-1)
    required_quantity = quantity(allow_null=True)
    unit = s.ChoiceField(choices=RecipeIngredient.Unit, allow_blank=True, required=False)
    unit_system = s.ChoiceField(choices=UnitSystem, allow_blank=True, required=False)
    checked = s.BooleanField(required=False)
    purchased_quantity = quantity()
    note = s.CharField(max_length=1000, required=False, allow_blank=True)
    merge = s.BooleanField(default=False)

    def validate(self, data):
        if self.instance:
            if not data or "ingredient_id" in data or "merge" in data:
                raise s.ValidationError("Edit an existing item without changing its identity.")
            if self.instance.source != "manual" and {"unit", "unit_system", "required_quantity"} & data.keys():
                raise s.ValidationError("Refresh calculated requirements using the generation endpoints.")
            if "unit" in data and self.instance.unit != data["unit"]:
                data.setdefault("unit_system", "")
        unit = data.get("unit", getattr(self.instance, "unit", ""))
        system = data.get("unit_system", getattr(self.instance, "unit_system", ""))
        if unit:
            system_for(unit, system)
        elif (system or data.get("required_quantity", getattr(self.instance, "required_quantity", None)) is not None
              or data.get("purchased_quantity", getattr(self.instance, "purchased_quantity", None))):
            raise s.ValidationError("A measured amount requires a unit.")
        return data


class Confirmation(StrictFields):
    confirm = s.BooleanField(default=False)
    preview_token = s.RegexField(r"^[a-f0-9]{64}$", required=False)


class Selection(StrictFields):
    recipe_id = s.UUIDField()
    servings = s.IntegerField(min_value=1, max_value=20, required=False)
    include_optional = s.BooleanField(default=False)
    optional_positions = s.ListField(child=s.IntegerField(min_value=1, max_value=65535), max_length=100, default=list)
    unit_system = s.ChoiceField(choices=list(SYSTEMS), default="us")

    def validate(self, data):
        positions = data["optional_positions"]
        if len(positions) != len(set(positions)) or (positions and data["include_optional"]):
            raise s.ValidationError("Invalid optional selection.")
        data["recipe_id"] = str(data["recipe_id"])
        return data


class Recipes(Confirmation):
    recipes = Selection(many=True, max_length=50)
    replace = s.BooleanField(default=False)

    def validate(self, data):
        ids = [row["recipe_id"] for row in data["recipes"]]
        if len(set(ids)) != len(ids) or (not ids and not data["replace"]):
            raise s.ValidationError("Supply unique recipes or explicitly replace with an empty selection.")
        return data


class LowStock(Confirmation):
    ingredient_ids = s.ListField(child=s.IntegerField(min_value=1, max_value=2**63-1),
                                 required=False, max_length=500)


class TransferLine(StrictFields):
    item_id = s.UUIDField()
    quantity = s.DecimalField(max_digits=14, decimal_places=6, min_value=Decimal("0.000001"))
    unit = s.ChoiceField(choices=RecipeIngredient.Unit, required=False)
    unit_system = s.ChoiceField(choices=UnitSystem, required=False, allow_blank=True)
    storage_location = s.ChoiceField(choices=StorageLocation)
    purchased_date = s.DateField()
    expiration_date = s.DateField(required=False, allow_null=True)
    expiration_type = s.ChoiceField(choices=ExpirationType, required=False)
    expiration_date_source = s.ChoiceField(choices=ExpirationSource, required=False)


class TransferInput(Confirmation):
    items = TransferLine(many=True, allow_empty=False, max_length=100)
