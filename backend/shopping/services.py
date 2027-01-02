from decimal import Decimal
from uuid import UUID

from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from ingredients.models import Ingredient
from inventory import stock
from inventory.conversion import STEP, converted, system_for
from inventory.models import InventorySource, StockMovement, StockThreshold
from inventory.serializers import ItemInput, check_ingredients
from recipes.scaling import number

from .models import ShoppingItem, Transfer
from .planning import plan


def rows_for(shopping_list):
    return shopping_list.items.filter(removed_at=None).select_related(
        "ingredient__category", "ingredient__nutrition").prefetch_related("ingredient__translations")


def set_purchase(item, values):
    if "purchased_quantity" in values:
        purchased = values["purchased_quantity"]
        if purchased < item.transferred_quantity:
            raise ValidationError("Purchased amount cannot be less than transferred stock.")
        item.purchased_quantity = purchased
        item.checked = purchased > 0 and (item.required_quantity is None or purchased >= item.required_quantity)
    if "checked" in values:
        if values["checked"]:
            if "purchased_quantity" not in values and not item.checked:
                item.purchased_quantity = item.required_quantity
            if item.purchased_quantity == 0:
                raise ValidationError("Enter the amount purchased.")
            if item.purchased_quantity is not None and item.required_quantity is not None and (
                    item.purchased_quantity < item.required_quantity):
                raise ValidationError("Partial purchases remain pending.")
        else:
            if values.get("purchased_quantity"):
                raise ValidationError("Cannot undo and measure a purchase in one operation.")
            item.purchased_quantity = Decimal(0)
        item.checked = values["checked"]
    if item.transferred_quantity and (item.purchased_quantity or 0) < item.transferred_quantity:
        raise ValidationError("Transferred purchases cannot be undone.")


def tracked(item):
    return bool(item.checked or item.purchased_quantity or item.transferred_quantity)


def edit(shopping_list, data, item=None):
    if item is None:
        check_ingredients([data])
        food = Ingredient.objects.select_related("nutrition").get(pk=data["ingredient_id"])
        if data.pop("merge", False):
            if "purchased_quantity" in data or "checked" in data or data.get("required_quantity") is None:
                raise ValidationError("Merge only measured, unpurchased requirements.")
            candidates = shopping_list.items.filter(removed_at=None, ingredient=food, source="manual",
                checked=False, purchased_quantity=0, required_quantity__isnull=False,
                note=data.get("note", "")).order_by("pk")
            for other in candidates:
                try:
                    value, _ = converted(food, data["required_quantity"], data["unit"], data.get("unit_system", ""),
                                         other.unit, other.unit_system)
                except ValidationError:
                    continue
                if value == value.quantize(STEP) and value + other.required_quantity < 10**14:
                    other.required_quantity += value
                    other.save()
                    return other
        item = ShoppingItem(shopping_list=shopping_list, ingredient=food, purchased_quantity=0, transferred_quantity=0)
    elif item.purchased_quantity and any(data.get(k, getattr(item, k)) != getattr(item, k) for k in ("unit", "unit_system")):
        raise ValidationError("Cannot change purchase units.")
    for key in ("required_quantity", "unit", "unit_system", "note"):
        if key in data:
            setattr(item, key, data[key])
    if not item._state.adding and ("unit" in data or "unit_system" in data):
        check_ingredients([dict(ingredient_id=item.ingredient_id, unit=item.unit)])
    set_purchase(item, data)
    if item.required_quantity is not None and item.purchased_quantity:
        item.checked = item.purchased_quantity >= item.required_quantity
    item.save()
    return item


def group_key(row):
    return row["ingredient_id"], row["unit"], row["unit_system"]


def generate(request, shopping_list, data, lang):
    selections = shopping_list.selections.copy()
    low = shopping_list.low_stock
    if "recipes" in data:
        if data["replace"]:
            selections.clear()
        selections.update({r["recipe_id"]: r for r in data["recipes"]})
        if len(selections) > 50:
            raise ValidationError("Up to 50 recipes per list.")
    else:
        limits = StockThreshold.objects.filter(user=request.user, ingredient__is_active=True)
        low = sorted(set(data["ingredient_ids"])) if "ingredient_ids" in data else list(
            limits.order_by("ingredient_id").values_list("ingredient_id", flat=True))
        if len(low) > 500:
            raise ValidationError("Choose at most 500 ingredients.")
        if low and set(low) != set(limits.filter(ingredient_id__in=low).values_list("ingredient_id", flat=True)):
            raise NotFound("Threshold not found.")

    result = plan(request, selections, low, lang)
    existing = {(i.ingredient_id, i.unit, i.unit_system): i for i in shopping_list.items.filter(
        removed_at=None).exclude(source="manual")}
    remove, preserve = [], []
    for row in result["items"]:
        old = existing.pop(group_key(row), None)
        if old:
            row["item_id"] = str(old.pk)
            # Eligible stock already includes any surviving transferred lots.
            if old.transferred_quantity and row["required_quantity"] is not None:
                row["required_quantity"] = number(Decimal(row["required_quantity"]) + old.transferred_quantity)
            if tracked(old):
                row["purchased_quantity"] = (number(old.purchased_quantity)
                                              if old.purchased_quantity is not None else None)
                row["transferred_quantity"] = number(old.transferred_quantity)
    for old in existing.values():
        (preserve if tracked(old) or old.note else remove).append(str(old.pk))
    result.update(preserved_item_ids=sorted(preserve), removed_item_ids=sorted(remove),
                  selections=selections, low_stock=low)
    return result


def apply_plan(shopping_list, result):
    shopping_list.selections = result["selections"]
    shopping_list.low_stock = result["low_stock"]
    shopping_list.items.filter(pk__in=result["removed_item_ids"]).update(removed_at=timezone.now())
    existing = shopping_list.items.in_bulk([row["item_id"] for row in result["items"] if "item_id" in row])
    create, update, links = [], [], []
    for row in result["items"]:
        pk = row.get("item_id")
        item = existing[UUID(pk)] if pk else ShoppingItem(shopping_list=shopping_list, ingredient_id=row["ingredient_id"])
        item.required_quantity = Decimal(row["required_quantity"]) if row["required_quantity"] is not None else None
        if item.required_quantity is not None and item.required_quantity >= 10**14:
            raise ValidationError("Requirement is too large.")
        if item.purchased_quantity and item.required_quantity is not None:
            item.checked = item.purchased_quantity >= item.required_quantity
        item.source = row["source"]
        item.unit, item.unit_system = row["unit"], row["unit_system"]
        item.threshold_id, item.calculation = row["threshold_id"], row["calculation"]
        item.updated_at = timezone.now()
        (update if pk else create).append(item)
        row["item_id"] = str(item.pk)
        for recipe_id in {r["recipe_id"] for r in item.calculation["recipes"]}:
            links.append(ShoppingItem.recipes.through(shoppingitem_id=item.pk, recipe_id=recipe_id))
    ShoppingItem.objects.bulk_create(create)
    ShoppingItem.objects.bulk_update(update, ["required_quantity", "source", "threshold", "calculation", "updated_at", "checked"])
    through = ShoppingItem.recipes.through
    through.objects.filter(shoppingitem_id__in=[item.pk for item in update]).delete()
    through.objects.bulk_create(links)


def transfer(request, shopping_list, data):
    lines = data["items"]
    ids = {line["item_id"] for line in lines}
    items = rows_for(shopping_list).filter(pk__in=ids).select_for_update(of=("self",)).in_bulk()
    if len(items) != len(ids):
        raise NotFound()
    inputs, amounts, preview = [], [], []
    balances = {pk: (item.purchased_quantity or 0) - item.transferred_quantity for pk, item in items.items()}
    for line in lines:
        item = items[line["item_id"]]
        if not item.unit or item.purchased_quantity is None:
            raise ValidationError("Measure the purchased item first.")
        lot = {k: v for k, v in line.items() if k != "item_id"}
        lot.setdefault("unit", item.unit)
        lot.setdefault("unit_system", item.unit_system if lot["unit"] == item.unit else "")
        system_for(lot["unit"], lot["unit_system"])
        lot["ingredient_id"] = item.ingredient_id
        serializer = ItemInput(data=lot, context={"request": request})
        serializer.is_valid(raise_exception=True)
        used, _ = converted(item.ingredient, lot["quantity"], lot["unit"], lot["unit_system"],
                            item.unit, item.unit_system)
        if used <= 0 or used > balances[item.pk] or used != used.quantize(STEP):
            raise ValidationError("Transfer exceeds balance or cannot be represented exactly in item units.")
        balances[item.pk] -= used
        inputs.append(dict(serializer.validated_data, source=InventorySource.SHOPPING_LIST))
        amounts.append((item, used))
        preview.append(dict(**lot, item_id=str(item.pk), debited=number(used), item_unit=item.unit,
                            transferable_quantity=number(balances[item.pk])))
    if data["confirm"]:
        lots = stock.add_items(request.user, inputs)
        for item, remaining in balances.items():
            row = items[item]
            row.transferred_quantity = row.purchased_quantity - remaining
            row.updated_at = timezone.now()
        ShoppingItem.objects.bulk_update(list(items.values()), ["transferred_quantity", "updated_at"])
        movements = {m.lot_id: m for m in StockMovement.objects.filter(user=request.user, item__in=lots)}
        links = []
        for lot, (item, used), row in zip(lots, amounts, preview, strict=True):
            movement = movements[lot.pk]
            links.append(Transfer(item=item, movement=movement, quantity=used))
            row.update(lot_id=str(lot.pk), movement_id=str(movement.pk))
        Transfer.objects.bulk_create(links)
    else:
        check_ingredients(inputs)
    return dict(items=preview)
