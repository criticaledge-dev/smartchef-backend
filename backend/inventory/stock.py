"""Stock writers share the lot lock, validation and append-only ledger."""
from decimal import Decimal, localcontext

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from ingredients.models import Ingredient

from .conversion import CALCULATION_PRECISION, converted, stored, system_for
from .models import InventorySource, MovementSource, InventoryItem, MovementType as Kind, StockMovement
from .reminders import invalidate, invalidate_depleted
from .serializers import ItemInput, check_ingredients


def locked_item(user, pk):
    rows = InventoryItem.objects.filter(user=user).select_related("ingredient__nutrition")
    return get_object_or_404(rows.select_for_update(of=("self",)), pk=pk)


def balance(item):
    return item.quantity, item.unit, item.unit_system


def entry(item, kind, previous=(None, "", ""), *, amount=None, description="", occurred_at=None, conversion=None):
    after = (None, "", "") if kind == Kind.REMOVAL else balance(item)
    quantity, unit, system = amount or (previous if kind == Kind.REMOVAL else after)
    return StockMovement(
        user_id=item.user_id, item_id=item.pk, lot_id=item.pk, ingredient_id=item.ingredient_id,
        ingredient_name=item.ingredient.name, storage_location=item.storage_location, movement_type=kind,
        previous_quantity=previous[0], previous_unit=previous[1], previous_unit_system=previous[2],
        new_quantity=after[0], new_unit=after[1], new_unit_system=after[2],
        quantity=quantity, unit=unit, unit_system=system,
        description=description, conversion=conversion or {},
        **({"occurred_at": occurred_at} if occurred_at else {}),
    )


@transaction.atomic
def add_items(user, inputs):
    check_ingredients(inputs)
    foods = Ingredient.objects.in_bulk({row["ingredient_id"] for row in inputs})
    rows = InventoryItem.objects.bulk_create([InventoryItem(user=user, **row) for row in inputs])
    for item in rows:
        item.ingredient = foods[item.ingredient_id]
    movements = []
    for item in rows:
        purchase = item.source == InventorySource.SHOPPING_LIST
        movement = entry(item, Kind.PURCHASE if purchase else Kind.INITIAL)
        if purchase:
            movement.source = MovementSource.SHOPPING_LIST
        movements.append(movement)
    StockMovement.objects.bulk_create(movements)
    return rows


def target_balance(item, quantity, unit, system, conversion_only):
    if quantity is not None and not unit:
        raise ValidationError({"unit": "Known quantities require a unit."})
    if not unit and system:
        raise ValidationError({"unit_system": "Supply a unit first."})
    if conversion_only:
        if item.quantity is None:
            raise ValidationError({"quantity": "Measure the lot before converting it."})
        exact, evidence = converted(item.ingredient, item.quantity, item.unit, item.unit_system, unit, system)
        return (stored(exact, evidence), unit, system), Kind.UNIT_CONVERSION, evidence
    kind = Kind.MEASUREMENT if item.quantity is None and quantity is not None else Kind.ADJUSTMENT
    return (quantity, unit, system), kind, {}


def write_balance(item, state, kind, *, amount=None, description="", occurred_at=None, conversion=None):
    before = balance(item)
    if state == before:
        raise ValidationError({"detail": "The operation does not change the balance."})
    item.quantity, item.unit, item.unit_system = state
    item.save()
    movement = entry(item, kind, before, amount=amount, description=description,
                     occurred_at=occurred_at, conversion=conversion)
    movement.save()
    if item.quantity == 0:
        invalidate(item)
    return movement


@transaction.atomic
def edit_item(user, pk, data, *, request=None):
    item = locked_item(user, pk)
    serializer = ItemInput(item, data=data, partial=True, context={"request": request})
    serializer.is_valid(raise_exception=True)
    changes = serializer.validated_data
    if changes.keys() & {"ingredient_id", "unit"}:
        check_ingredients([changes], current=item)
    replace = changes.get("ingredient_id", item.ingredient_id) != item.ingredient_id
    if replace:
        entry(item, Kind.REMOVAL, balance(item)).save()
        item.ingredient = Ingredient.objects.get(pk=changes["ingredient_id"])
    date_fields = ("purchased_date", "opened_date", "expiration_date", "expiration_type",
                   "expiration_date_source", "manufacturer_storage_instructions")
    for field in ("note", "storage_location", *date_fields):
        if field in changes:
            setattr(item, field, changes[field])
    unit = changes.get("unit", item.unit)
    system = changes.get("unit_system", item.unit_system if unit == item.unit else "")
    quantity = changes.get("quantity", item.quantity)
    # An edit of the display unit cannot also silently redefine the amount.
    changing_unit = (unit, system) != (item.unit, item.unit_system)
    if replace and changing_unit and item.quantity is not None and "quantity" not in changes:
        raise ValidationError({"quantity": "Specify the new ingredient's balance explicitly."})
    convert_only = not replace and changing_unit and item.quantity is not None and quantity is not None
    state, kind, info = target_balance(item, quantity, unit, system, convert_only)
    if convert_only and "quantity" in changes and quantity != state[0]:
        raise ValidationError({"quantity": "Use a separate adjustment to correct the converted balance."})
    if replace:
        item.quantity, item.unit, item.unit_system = state
        item.save()
        entry(item, Kind.INITIAL, conversion=info).save()
    elif state != balance(item):
        write_balance(item, state, kind, conversion=info)
    else:
        item.save()
    if replace or changes.keys() & {"expiration_date", "expiration_type", "expiration_date_source"}:
        invalidate(item)
    return item


@transaction.atomic
def remove_item(user, pk):
    item = locked_item(user, pk)
    entry(item, Kind.REMOVAL, balance(item)).save()
    item.delete()


@transaction.atomic
def record(user, pk, params):
    item = locked_item(user, pk)
    kind = params["movement_type"]
    quantity = params.get("quantity")
    unit = params.get("unit", item.unit)
    system = params.get("unit_system", item.unit_system if unit == item.unit else "")
    check_ingredients([{"unit": unit}], current=item)
    details = {"description": params.get("description", ""), "occurred_at": params.get("occurred_at")}

    if kind in (Kind.PURCHASE, Kind.CONSUMPTION, Kind.WASTE):
        if item.quantity is None:
            raise ValidationError({"quantity": "Unknown balance. Measure it before adding or subtracting."})
        system_for(unit, system)
        delta, info = converted(item.ingredient, quantity, unit, system, item.unit, item.unit_system)
        with localcontext() as ctx:
            ctx.prec = CALCULATION_PRECISION
            change = delta if kind == Kind.PURCHASE else -delta
            result = stored(item.quantity + change, info)
        return write_balance(item, (result, item.unit, item.unit_system), kind,
                             amount=(quantity, unit, system), conversion=info, **details)

    state, operation, info = target_balance(item, quantity, unit, system, kind == Kind.UNIT_CONVERSION)
    if kind == Kind.MEASUREMENT:
        operation = Kind.MEASUREMENT
    return write_balance(item, state, operation, conversion=info, **details)


@transaction.atomic
def post_cooking(user, event_id, changes, *, reverse=False):
    """All lot locks are already held. Append one ledger entry per lot."""
    movements, lots, depleted = [], [], []
    seen = set()
    for lot, quantity, evidence in changes:
        if lot.user_id != user.pk or lot.pk in seen or quantity <= 0 or lot.quantity is None:
            raise ValidationError("Invalid cooking balance.")
        seen.add(lot.pk)
        previous = balance(lot)
        target = lot.quantity + quantity if reverse else lot.quantity - quantity
        lot.quantity = stored(target, evidence)
        if lot.quantity != target:
            raise ValidationError("The cooking balance must be exact.")
        lot.updated_at = timezone.now()
        kind = Kind.ADJUSTMENT if reverse else Kind.CONSUMPTION
        movement = entry(lot, kind, previous, amount=(quantity, lot.unit, lot.unit_system),
                         conversion=dict(evidence, cooking_event_id=str(event_id), reversal=reverse))
        movement.source = MovementSource.COOKING
        lots.append(lot)
        movements.append(movement)
        if lot.quantity == 0:
            depleted.append(lot.pk)
    InventoryItem.objects.bulk_update(lots, ["quantity", "updated_at"])
    StockMovement.objects.bulk_create(movements)
    if depleted:
        invalidate_depleted(user, depleted)
    return movements
