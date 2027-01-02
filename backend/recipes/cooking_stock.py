"""Party-level cooking writes. The request transaction owns the user/event and lot locks."""
from decimal import Decimal

from django.shortcuts import get_object_or_404
from django.utils import timezone

from inventory import stock
from inventory.models import InventoryItem
from inventory.expiration import today_for
from inventory.conversion import LIMIT
from recipes.scaling import number

from .models import CookingStock
from .personal import Conflict


def locked_lots(user, ids):
    rows = InventoryItem.objects.filter(user=user, pk__in=ids).select_related(
        "ingredient").order_by("pk").select_for_update(of=("self",))
    return {str(lot.pk): lot for lot in rows}


def movement_rows(changes, movements):
    return [
        dict(lot_id=str(lot.pk), ingredient_id=lot.ingredient_id, movement_id=str(move.pk),
             quantity=number(quantity), unit=lot.unit, unit_system=lot.unit_system,
             previous_quantity=number(move.previous_quantity), remaining_quantity=number(lot.quantity),
             updated_at=lot.updated_at.isoformat(), occurred_at=move.occurred_at.isoformat(),
             movement_type=move.movement_type, source=move.source)
        for (lot, quantity, _), move in zip(changes, movements, strict=True)
    ]


def apply(event, report, locked):
    changes = []
    for row in report["usage_plan"]:
        lot = locked[row["lot_id"]]
        changes.append((lot, Decimal(row["quantity"]), dict(row["conversion"],
            equivalent_quantity=row["equivalent_quantity"], equivalent_unit=row["equivalent_unit"])))
    movements = stock.post_cooking(event.user, event.pk, changes)
    report.update(event_id=str(event.pk), recipe_snapshot=event.snapshot, movements=movement_rows(changes, movements))
    operation = CookingStock.objects.create(event_uuid=event.pk, user=event.user, event=event, snapshot=report)
    operation.movements.add(*movements)
    return operation


def reverse(request, pk, lang):
    # The original UUID is retained even after deletion of the diary entry.
    operation = get_object_or_404(CookingStock.objects.select_for_update(), user=request.user, pk=pk)
    if operation.reversed_at:
        raise Conflict("Bu işlem zaten geri alındı." if lang == "tr" else "Already reversed.")
    rows = operation.snapshot["movements"]
    lots = locked_lots(request.user, [r["lot_id"] for r in rows])
    today = today_for(request)
    problems, changes = [], []
    for row in rows:
        lot = lots.get(row["lot_id"])
        if lot is None:
            reason = "deleted"
        elif lot.expiration_date is None or lot.expiration_date < today or not lot.ingredient.is_active:
            reason = "date_or_ingredient"
        elif (lot.ingredient_id, lot.unit, lot.unit_system) != (
                row["ingredient_id"], row["unit"], row["unit_system"]):
            reason = "identity_or_unit"
        elif (lot.updated_at.isoformat() != row["updated_at"] or lot.quantity != Decimal(row["remaining_quantity"])):
            reason = "balance_or_label"
        elif lot.quantity + Decimal(row["quantity"]) >= LIMIT:
            reason = "capacity"
        else:
            changes.append((lot, Decimal(row["quantity"]), {"reverses_movement_id": row["movement_id"]}))
            continue
        problems.append({"lot_id": row["lot_id"], "reason": reason})
    if problems:
        raise Conflict(dict(detail="Parti silinmiş, değişmiş veya tarihi uygun değil. Stoku kontrol edin."
                            if lang == "tr" else "Missing, modified or expired lot. Reconcile stock manually.",
                            lots=problems))
    movements = stock.post_cooking(request.user, pk, changes, reverse=True)
    operation.movements.add(*movements)
    operation.corrections = movement_rows(changes, movements)
    operation.reversed_at = timezone.now()
    operation.save(update_fields=["reversed_at", "corrections"])
    return dict(event_id=str(pk), stock_update_status=operation.status, stock_update=operation.history(),
                detail="Yalnız stok kaydı düzeltildi." if lang == "tr" else "Only inventory balances were corrected.")
