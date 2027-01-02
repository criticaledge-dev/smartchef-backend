"""Read-only matching. A lot is counted once per recipe, never reserved."""
from collections import defaultdict
from decimal import Decimal, localcontext

from rest_framework.exceptions import ValidationError

from ingredients.allergens import localized_food
from recipes.nutrition import selected_lines
from recipes.scaling import CALCULATION_PRECISION, number, serving_target

from .conversion import converted
from .expiration import active_lots, evaluate_date

D = Decimal


def inventory_index(user, ingredient_ids, today, lang):
    index = defaultdict(list)
    lots = active_lots(user).filter(ingredient_id__in=ingredient_ids).select_related(
        "ingredient").order_by("expiration_date", "added_at", "pk")
    for lot in lots:
        index[lot.ingredient_id].append((lot, evaluate_date(lot, today, lang)))
    return index


def amount(food, quantity, unit, system, target, target_system):
    try:
        return converted(food, quantity, unit, system, target, target_system)[0]
    except ValidationError:
        return None


def requirement(lines, system):
    # Prefer the first recipe unit; for mixed measures try a common verified mass.
    food = lines[0].ingredient
    for target in dict.fromkeys([lines[0].unit, "g"]):
        values = [amount(food, row.quantity, row.unit, system, target, system) for row in lines]
        if None not in values:
            return target, sum(values)
    return None, None


def match(lines, lots, servings, base, system, lang):
    food = lines[0].ingredient
    unit, baseline = requirement(lines, system)
    required = baseline * servings / base if baseline is not None else None
    known = eligible = D(0)
    unknown = False
    incompatible = unit is None
    uncertain_eligible = False
    details, plan = [], []
    for lot, date in lots:
        auto = date["eligible_for_auto_recommendation"]
        value = None
        if lot.quantity is None:
            unknown = True
            uncertain_eligible |= not date["requires_review"]
        elif unit:
            value = amount(food, lot.quantity, lot.unit, lot.unit_system, unit, system)
            if value is None:
                incompatible = True
                uncertain_eligible |= auto
        details.append(dict(lot_id=str(lot.pk), quantity=number(lot.quantity) if lot.quantity is not None else None, unit=lot.unit,
                            unit_system=lot.unit_system, expiration_date=lot.expiration_date,
                            expiration_type=lot.expiration_type, converted_quantity=number(value) if value is not None else None, **date))
        if value is None:
            continue
        known += value
        if auto:
            used = min(value, max(D(0), required - eligible))
            eligible += value
            if used:
                plan.append(dict(ingredient_id=food.pk, lot_id=str(lot.pk), quantity=number(used),
                                 unit=unit, unit_system=system, expiration_date=lot.expiration_date))

    def capacity(total):
        if baseline is None:
            return 0
        return min(20, int(total * base // baseline))

    if not lots:
        status = "missing"
    elif baseline is not None and known * base >= baseline * servings:
        status = "sufficient"
    elif unknown:
        status = "unknown_quantity"
    elif incompatible:
        status = "incompatible_unit"
    else:
        status = "insufficient"
    review = any(row["requires_review"] for row in details)
    uncertain = unknown or incompatible
    enough = baseline is not None and eligible * base >= baseline * servings
    return dict(
        ingredient_id=food.pk, name=localized_food(food, lang), positions=[r.position for r in lines],
        required_quantity=number(required) if required is not None else None, required_unit=unit,
        available_quantity=None if uncertain else number(known), known_quantity=number(known),
        eligible_quantity=None if uncertain_eligible or unit is None else number(eligible),
        known_eligible_quantity=number(eligible),
        missing_quantity=("0" if status == "sufficient" else None if uncertain else number(
            (baseline * servings - known * base) / base)),
        quantity_status=status, status="requires_review" if status == "sufficient" and not enough else status,
        conversion_status="incompatible_unit" if incompatible else "unknown_quantity" if unknown else "complete",
        requires_review=review, contributing_lots=details, usage_plan=plan,
        max_servings=capacity(known), eligible_max_servings=capacity(eligible),
        uncertain=uncertain, eligible_uncertain=uncertain_eligible or unit is None,
        eligible_sufficient=enough, present=bool(lots),
    )


def coverage(rows, eligible=False):
    def state(row):
        if not eligible:
            return row["quantity_status"]
        if row["eligible_sufficient"]:
            return "sufficient"
        if row["eligible_uncertain"]:
            return "incompatible_unit"
        return "insufficient" if row["known_eligible_quantity"] != "0" else "missing"

    states = [state(row) for row in rows]
    total = len(rows)
    sufficient = states.count("sufficient")
    missing = states.count("missing")
    insufficient = states.count("insufficient")
    uncertain = total - sufficient - missing - insufficient
    present = sum(row["present"] for row in rows)
    status = "available" if sufficient == total else "uncertain" if uncertain else (
        "unavailable" if missing == total else "partially_available")
    prefix = "eligible_" if eligible else ""
    return dict(availability_status=status, required_ingredient_count=total,
                sufficient_ingredient_count=sufficient, missing_ingredient_count=missing,
                insufficient_ingredient_count=insufficient, uncertain_ingredient_count=uncertain,
                ingredient_coverage_percentage=number(D(100) * sufficient / total),
                presence_percentage=number(D(100) * present / total) if not eligible else
                number(D(100) * sum(r["known_eligible_quantity"] != "0" for r in rows) / total),
                max_servings=min(row[prefix + "max_servings"] for row in rows),
                max_servings_uncertain=any(row[prefix + "uncertain"] for row in rows))


def availability(recipe, index, servings=None, profile_servings=None, *, include_optional=False,
                 optional_positions=(), unit_system="us", lang="en"):
    lines = selected_lines(recipe, include_optional, optional_positions)
    source, target = serving_target(recipe, servings, profile_servings)
    groups = defaultdict(list)
    for line in lines:
        groups[line.ingredient_id].append(line)
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        rows = [match(group, index.get(pk, ()), target, recipe.default_servings,
                      unit_system, lang) for pk, group in groups.items()]
        return dict(recipe_id=str(recipe.pk), name=getattr(recipe, "name_" + lang), language=lang,
                    servings=target, servings_source=source,
                    unit_system=unit_system, ingredients=rows, **coverage(rows),
                    date_eligible=coverage(rows, True),
                    insufficient_ingredients=[r["ingredient_id"] for r in rows if r["quantity_status"] == "insufficient"],
                    unknown_quantities=[r["ingredient_id"] for r in rows if any(
                        lot["quantity"] is None for lot in r["contributing_lots"])],
                    incompatible_units=[r["ingredient_id"] for r in rows if r["conversion_status"] == "incompatible_unit"],
                    missing_ingredients=[r["ingredient_id"] for r in rows if not r["present"]],
                    review_lots=[lot["lot_id"] for r in rows for lot in r["contributing_lots"]
                                 if lot["requires_review"]],
                    usage_plan=[entry for r in rows for entry in r["usage_plan"]])
