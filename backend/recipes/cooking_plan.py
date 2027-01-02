"""Preview cooking in recipe units, debiting only representable amounts in each lot's native unit."""
from decimal import Decimal, ROUND_DOWN, localcontext

from rest_framework.exceptions import ValidationError

from inventory.availability import availability, inventory_index
from inventory.conversion import STEP, converted, system_for
from inventory.expiration import today_for
from profiles.models import UserProfile

from .compatibility import OK, SearchPolicy, evaluate
from .nutrition import selected_lines
from .scaling import CALCULATION_PRECISION, number


def actual_target(row, override, system):
    required, unit = row["required_quantity"], row["required_unit"]
    if override.get("skip"):
        return Decimal(0), unit, system
    if "quantity" not in override:
        return Decimal(required) if required is not None else None, unit, system
    actual_unit = override.get("unit", unit)
    if not actual_unit:
        raise ValidationError("Specify an actual unit for this ingredient.")
    standard = override.get("unit_system", system if actual_unit == unit else "")
    system_for(actual_unit, standard)
    return override["quantity"], actual_unit, standard


def allocate(food, row, override, lots, system):
    target, unit, standard = actual_target(row, override, system)
    chosen = [str(key) for key in override.get("lot_ids", [])]
    if set(chosen) - {str(lot.pk) for lot, date in lots}:
        raise ValidationError({"lot_ids": "Choose active lots of this ingredient from your own inventory."})
    remaining = target
    planned, candidates = [], []
    eligible = Decimal(0)
    for lot, date in lots:
        detail = dict(lot_id=str(lot.pk), unit=lot.unit, unit_system=lot.unit_system,
                      current_quantity=number(lot.quantity) if lot.quantity is not None else None,
                      expiration_date=lot.expiration_date, expiration_type=lot.expiration_type,
                      expiration_date_source=lot.expiration_date_source, updated_at=lot.updated_at, **date)
        candidates.append(detail)
        if not date["eligible_for_auto_recommendation"]:
            detail["excluded_reason"] = "unknown_quantity" if lot.quantity is None else "date_review"
            continue
        if chosen and str(lot.pk) not in chosen:
            detail["excluded_reason"] = "not_selected"
            continue
        if target is None:
            detail["excluded_reason"] = "unknown_requirement"
            continue
        try:
            capacity, _ = converted(food, lot.quantity, lot.unit, lot.unit_system, unit, standard)
            eligible += capacity
            if not remaining:
                continue
            if capacity <= remaining:
                debit = lot.quantity
            else:
                exact, _ = converted(food, remaining, unit, standard, lot.unit, lot.unit_system)
                debit = min(lot.quantity, exact.quantize(STEP, rounding=ROUND_DOWN))
            if not debit:
                detail["excluded_reason"] = "below_precision"
                continue
            used, evidence = converted(food, debit, lot.unit, lot.unit_system, unit, standard)
        except ValidationError:
            detail["excluded_reason"] = "incompatible_unit"
            continue
        remaining = max(Decimal(0), remaining - used)
        planned.append(dict(lot_id=str(lot.pk), ingredient_id=food.pk, quantity=number(debit),
                            unit=lot.unit, unit_system=lot.unit_system, equivalent_quantity=number(used),
                            equivalent_unit=unit, previous_quantity=number(lot.quantity),
                            remaining_quantity=number(lot.quantity - debit), conversion=evidence,
                            expiration_date=lot.expiration_date, expiration_type=lot.expiration_type))

    unresolved = target is None or any(lot.get("excluded_reason") in (
        "unknown_quantity", "incompatible_unit") for lot in candidates)
    return dict(ingredient_id=food.pk, name=row["name"], positions=row["positions"],
                required_quantity=row["required_quantity"], required_unit=row["required_unit"],
                actual_quantity=number(target) if target is not None else None, actual_unit=unit,
                unit_system=standard, skipped=target == 0, available_quantity=row["available_quantity"],
                known_quantity=row["known_quantity"], selected_eligible_quantity=number(eligible),
                used_quantity=number(target - remaining) if target is not None else None,
                missing_quantity=number(remaining) if remaining is not None else None,
                uncertain=unresolved, lots=candidates, usage_plan=planned)


def preview(request, recipe, event, values, lang):
    user = request.user
    servings = event.servings if event else values.get("servings")
    default = None
    if servings is None:
        default = UserProfile.objects.filter(user=user).values_list("default_servings", flat=True).first()
    options = {k: values[k] for k in ("include_optional", "optional_positions", "unit_system")}
    try:
        lines = selected_lines(recipe, options["include_optional"], options["optional_positions"])
        foods = {line.ingredient_id: line.ingredient for line in lines}
        today = today_for(request)
        index = inventory_index(user, foods, today, lang)
        report = availability(recipe, index, servings, default, lang=lang, **options)
        check = evaluate(recipe, user, policy=SearchPolicy(user, {"use_profile_preferences": True}),
                         servings=report["servings"], lang=lang, **options)
    except ValueError as exc:
        raise ValidationError({"detail": str(exc)}) from None
    overrides = {item["ingredient_id"]: item for item in values["usage"]}
    if len(overrides) != len(values["usage"]) or overrides.keys() - foods.keys():
        raise ValidationError({"usage": "Each selected ingredient may appear once."})
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        rows = []
        for row in report["ingredients"]:
            pk = row["ingredient_id"]
            rows.append(allocate(foods[pk], row, overrides.get(pk, {}), index[pk], options["unit_system"]))
    plan = [entry for row in rows for entry in row["usage_plan"]]
    return dict(recipe_id=str(recipe.pk), event_id=str(event.pk) if event else None,
                recipe_version=recipe.updated_at, event_servings=event.servings if event else None,
                event_cooked_at=event.cooked_at if event else None,
                recipe_lines=[dict(position=line.position, ingredient_id=line.ingredient_id,
                                   quantity=number(line.quantity), unit=line.unit, optional=line.optional)
                              for line in lines],
                servings=report["servings"], servings_source="history" if event else report["servings_source"],
                local_date=today, language=lang, unit_system=options["unit_system"],
                included_positions=check["included_positions"], ingredients=rows, usage_plan=plan,
                compatibility_status=check["overall_status"], warnings=check["warnings"],
                restriction_reasons=check["reasons"],
                requires_review=check["overall_status"] != OK or any(
                    row["uncertain"] or row["missing_quantity"] != "0" or any(
                        lot["requires_review"] or lot.get("excluded_reason") in ("below_precision", "date_review")
                        for lot in row["lots"]) for row in rows),
                can_confirm=bool(plan))
