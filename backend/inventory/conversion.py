"""Inventory conversions use the same ingredient identity and portion evidence as recipe scaling."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from types import SimpleNamespace

from rest_framework.exceptions import ValidationError

from recipes.scaling import CALCULATION_PRECISION, MASS, SYSTEMS, VOLUME, convert, number

D = Decimal
AMBIGUOUS = {unit for unit in VOLUME if len({table[unit] for table in SYSTEMS.values()}) > 1}
STEP = D("0.000001")
LIMIT = D("100000000")


def system_for(unit, system):
    if system and system not in SYSTEMS:
        raise ValidationError({"unit_system": "Unknown measurement system."})
    if unit in AMBIGUOUS and not system:
        raise ValidationError({"unit_system": "Specify the standard for this household measure."})
    return system or "us"


def grams_per_unit(food, unit, system):
    # Never rely on a recipe's manually entered grams for another lot.
    line = SimpleNamespace(ingredient=food, unit=unit, quantity=D(1), grams=None)
    grams, source = convert(line, system_for(unit, system))
    if grams is None:
        raise ValidationError({"unit": f"No verified gram equivalent for {unit}: {source}."})
    return grams, source


def converted(food, quantity, unit, system, target, target_system):
    if unit == target and system == target_system:
        return quantity, {}
    left = system_for(unit, system)
    right = system_for(target, target_system)
    info = dict(from_unit=unit, to_unit=target, from_system=system, to_system=target_system)
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        if unit in MASS and target in MASS:
            amount = quantity * MASS[unit] / MASS[target]
            info.update(type="mass", reference="nist-kitchen")
        elif unit in VOLUME and target in VOLUME:
            factor, divisor = SYSTEMS[left][unit], SYSTEMS[right][target]
            amount = quantity * factor / divisor
            info.update(type="volume", from_ml=str(factor), to_ml=str(divisor), reference="nist-kitchen")
        else:
            start, evidence = grams_per_unit(food, unit, system)
            end, destination = grams_per_unit(food, target, target_system)
            amount = quantity * start / end
            info.update(type="ingredient", from_grams=number(start), to_grams=number(end),
                        from_evidence=evidence, to_evidence=destination)
        info.update(converted_quantity=number(amount), precision=ctx.prec)
        return amount, info


def stored(value, evidence):
    if value < 0:
        raise ValidationError({"quantity": "Insufficient stock."})
    if value >= LIMIT:
        raise ValidationError({"quantity": "Stock exceeds the supported range."})
    result = value.quantize(STEP, rounding=ROUND_HALF_UP)
    if result >= LIMIT or (value and not result):
        raise ValidationError({"quantity": "Cannot represent this balance in the selected unit."})
    if value != result:
        evidence.update(unrounded_balance=number(value), rounding="half_up", decimal_places=6)
    return result
