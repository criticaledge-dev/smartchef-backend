"""Read-only totals. A missing lot amount never contributes zero."""
from decimal import Decimal, localcontext

from rest_framework.exceptions import ValidationError

from .conversion import CALCULATION_PRECISION, MASS, VOLUME, converted, number, system_for


def default_unit(lots):
    if all(item.unit in VOLUME for item in lots):
        return "ml"
    if lots and all(item.unit == lots[0].unit for item in lots):
        if lots[0].unit not in MASS:
            return lots[0].unit
    return "g"


def group_amounts(food, lots, unit, system):
    buckets = {}
    for item in lots:
        try:
            system_for(item.unit, item.unit_system)
            amount, _ = converted(food, item.quantity, item.unit, item.unit_system, unit, system)
            key = (unit, system, None)
        except ValidationError:
            # Combine only measurements with a common known basis.
            if item.unit in MASS:
                key = ("g", "", None)
                amount = item.quantity * MASS[item.unit]
            elif item.unit in VOLUME and item.unit_system:
                key = ("ml", "", None)
                amount, _ = converted(food, item.quantity, item.unit, item.unit_system, "ml", "")
            else:
                key = (item.unit, item.unit_system, str(item.pk) if item.unit in VOLUME else None)
                amount = item.quantity
        buckets[key] = buckets.get(key, Decimal(0)) + amount
    return buckets


def summarize(food):
    lots = food.lots
    known = [lot for lot in lots if lot.quantity is not None]
    missing = len(lots) - len(known)
    limit = next(iter(food.limits), None)
    unit, system = (limit.unit, limit.unit_system) if limit else (default_unit(known), "")

    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        buckets = group_amounts(food, known, unit, system)
    total = buckets.get((unit, system, None)) if len(buckets) == 1 else None
    complete = bool(known) and missing == 0 and total is not None
    state = "unknown"
    if known and not missing and all(lot.quantity == 0 for lot in known):
        state = "out_of_stock"
    elif complete:
        state = "low_stock" if limit and total < limit.quantity else "sufficient"

    return dict(
        ingredient_id=food.pk, ingredient_name=food.display_name, lot_count=len(lots),
        known_total=number(total) if total is not None else None, unit=unit if total is not None else None,
        unit_system=system if total is not None else None,
        unknown_lot_count=missing, complete=complete, status=state,
        groups=[dict(quantity=number(value), unit=code, unit_system=standard, lot_id=pk)
                for (code, standard, pk), value in buckets.items()],
        threshold=None if not limit else dict(quantity=number(limit.quantity), unit=limit.unit,
                                              unit_system=limit.unit_system),
    )
