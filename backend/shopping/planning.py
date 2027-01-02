"""Pure demand aggregation over an owner-scoped, date-screened stock snapshot."""
from collections import defaultdict
from decimal import Decimal, ROUND_CEILING, localcontext

from rest_framework.exceptions import NotFound, ValidationError

from ingredients.allergens import localized_food
from inventory.availability import amount, inventory_index
from inventory.conversion import STEP, system_for
from inventory.expiration import today_for
from inventory.models import StockThreshold
from inventory.summary import summarize
from profiles.models import UserProfile
from recipes.availability_views import prepared
from recipes.compatibility import SearchPolicy, evaluate
from recipes.nutrition import selected_lines
from recipes.personal import visible
from recipes.scaling import CALCULATION_PRECISION, MASS, VOLUME, number, serving_target


def destination(food, unit, system, groups):
    system_for(unit, system)
    if unit in MASS:
        return "g", "", MASS[unit]
    if unit in VOLUME:
        unit_out, standard = "ml", ""
    else:
        unit_out, standard = unit, ""
    for target, target_system in groups:
        factor = amount(food, Decimal(1), unit, system, target, target_system)
        if factor is not None:
            return target, target_system, factor
    if unit == unit_out:
        return unit_out, standard, Decimal(1)
    return unit_out, standard, amount(food, Decimal(1), unit, system, unit_out, standard)


def collect(user, selections, low_stock, lang):
    demands = defaultdict(dict)
    checks = []
    if selections:
        rows = prepared(visible(user).filter(pk__in=selections))
        default = UserProfile.objects.filter(user=user).values_list("default_servings", flat=True).first()
        policy = SearchPolicy(user, {"use_profile_preferences": True})
        for recipe in rows:
            key = str(recipe.pk)
            choice = selections[key]
            system = choice["unit_system"]
            options = {k: choice[k] for k in ("include_optional", "optional_positions")}
            try:
                _, count = serving_target(recipe, choice.get("servings"), default)
                lines = selected_lines(recipe, **options)
                result = evaluate(recipe, user, policy=policy, servings=count, unit_system=system, lang=lang, **options)
            except ValueError as exc:
                raise ValidationError({"recipes": str(exc)}) from None
            checks.append(dict(recipe_id=key, status=result["overall_status"], reasons=result["reasons"],
                               recommendation_preference=recipe.recommendation_preference))
            for line in lines:
                food = line.ingredient
                quantity = line.quantity * count / recipe.default_servings
                demands[food.pk].setdefault("food", food)
                demands[food.pk].setdefault("lines", []).append(
                    (line.unit, system, quantity, dict(recipe_id=key, position=line.position, servings=count,
                                                       quantity=number(quantity), unit=line.unit, unit_system=system)))
        if len(checks) != len(selections):
            raise NotFound("Recipe not found.")
    limits = StockThreshold.objects.filter(user=user, ingredient_id__in=low_stock,
                                           ingredient__is_active=True).select_related("ingredient__nutrition")
    for limit in limits:
        demands[limit.ingredient_id].update(food=limit.ingredient, limit=limit)
    return demands, checks


def groups_for(demand):
    food = demand["food"]
    grouped = {}
    lines = demand.get("lines", [])
    limit = demand.get("limit")
    if limit:
        lines = [*lines, (limit.unit, limit.unit_system, limit.quantity, None)]
    # Stable targets independent of request order. Never use a recipe's private gram override.
    for unit, system, quantity, origin in sorted(lines, key=lambda x: (x[0] not in MASS, x[0], x[1])):
        target, standard, factor = destination(food, unit, system, grouped)
        group = grouped.setdefault((target, standard), dict(recipe=Decimal(0), minimum=Decimal(0), origins=[]))
        if origin:
            group["recipe"] += quantity * factor
            group["origins"].append(origin)
        else:
            group["minimum"] = quantity * factor
    return grouped


def calculate(food, demand, lots, lang):
    groups = groups_for(demand)
    limit = demand.get("limit")
    food.display_name = localized_food(food, lang)
    food.limits = [limit] if limit else []
    food.lots = [lot for lot, date in lots if date["eligible_for_auto_recommendation"]]
    summary = summarize(food) if limit and food.lots else None
    reviews = [str(lot.pk) for lot, date in lots if date["requires_review"]]
    unknown = [str(lot.pk) for lot, date in lots if lot.quantity is None and date["expiration_status"] != "expired"]
    # A lot convertible to several targets must still be allocated at most once.
    used_lots = set()
    for (unit, system), demand_group in groups.items():
        known = Decimal(0)
        incompatible = []
        for lot in food.lots:
            if lot.pk in used_lots:
                continue
            value = amount(food, lot.quantity, lot.unit, lot.unit_system, unit, system)
            if value is None:
                incompatible.append(str(lot.pk))
            else:
                known += value
                used_lots.add(lot.pk)
        target = max(demand_group["recipe"], demand_group["minimum"])
        gap = max(Decimal(0), target - known)
        reason = None
        if gap and (unknown or incompatible):
            reason = "unknown_quantity" if unknown else "incompatible_unit"
        needed = None if reason else gap.quantize(STEP, rounding=ROUND_CEILING)
        if needed is not None and needed >= 10**14:
            raise ValidationError("Requirement exceeds supported precision.")
        yield dict(ingredient_id=food.pk, ingredient_name=food.display_name,
                   source="recipe" if demand_group["origins"] else "low_stock",
                   threshold_id=limit.pk if limit and demand_group["minimum"] else None,
                   required_quantity=number(needed) if needed is not None else None, unit=unit, unit_system=system,
                   calculation=dict(recipe_total=number(demand_group["recipe"]),
                                    minimum=number(demand_group["minimum"]), target=number(target),
                                    known_eligible_stock=number(known), rule="max(recipe, minimum) - eligible_stock",
                                    recipes=demand_group["origins"], review_lots=reviews, unknown_lots=unknown,
                                    incompatible_lots=incompatible, reason=reason,
                                    stock_status=summary["status"] if summary else "out_of_stock" if limit else None))


def plan(request, selections, low_stock, lang):
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        demands, checks = collect(request.user, selections, low_stock, lang)
        stock = inventory_index(request.user, demands.keys(), today_for(request), lang)
        rows = [row for pk, demand in sorted(demands.items())
                for row in calculate(demand["food"], demand, stock[pk], lang)]
        return dict(items=[r for r in rows if r["required_quantity"] != "0"],
                    covered=[r for r in rows if r["required_quantity"] == "0"], compatibility=checks)
