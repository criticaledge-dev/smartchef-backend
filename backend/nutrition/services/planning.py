from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

from .distribution import CENT, GRAM_FIELDS, allocate, precision, split_meals
from .macros import macro_plan, nutrient_fields
from .target_constants import MAX_CALORIES, MIN_CALORIES

VERSION = "weekly-plan-1.0"
ASSUMPTIONS = [
    "Meal weights and weekly calorie redistribution are SmartChef product choices.",
    "No exercise calories or second activity multiplier are added. Cycling has no assumed advantage.",
    "Display remainders use meal position or ISO weekday to resolve ties.",
]


def weekly_calories(base, days, enabled, extra, macro_mode):
    base = Decimal(base)
    n = len(days)
    if not base.is_finite() or not MIN_CALORIES <= base <= MAX_CALORIES:
        raise ValueError("Invalid base calories.")
    if len(set(days)) != n or any(type(d) is not int or not 1 <= d <= 7 for d in days):
        raise ValueError("Use unique ISO weekdays 1–7.")
    if extra is not None and (not Decimal(extra).is_finite() or extra <= 0 or extra > MAX_CALORIES):
        raise ValueError("Training day extra must be positive and within calorie limits.")
    if not enabled:
        return [base] * 7
    if not 1 <= n <= 6 or extra is None:
        raise ValueError("Cycling requires 1–6 training days and a positive training_day_extra_kcal.")
    if macro_mode == "custom_grams":
        raise ValueError("Fixed grams conflict with cycling. Choose custom_percentage or disable cycling.")
    training = base + extra
    rest_total = base * (7 - n) - n * extra
    if training > MAX_CALORIES or rest_total < MIN_CALORIES * (7 - n):
        raise ValueError("Training or rest calories outside limits. Reduce the extra or disable cycling.")
    # Allocate the exact remaining budget instead of rounding a recurring quotient seven times.
    rest = iter(allocate(rest_total, [1] * (7 - n), precision(base)))
    return [training if weekday in days else next(rest) for weekday in range(1, 8)]


def build_week(monday, target, settings, dietary, layout, weights, training):
    base = target["target_calories"]
    days = training["training_days"]
    enabled = training["calorie_cycling_enabled"]
    values = weekly_calories(base, days, enabled, training["training_day_extra_kcal"], settings.macro_mode)
    plans = []
    by_calories = {}
    for weekday, calories in enumerate(values, 1):
        if calories not in by_calories:
            by_calories[calories] = macro_plan(
                {**target, "target_calories": calories}, settings, dietary
            )
        result = by_calories[calories]
        macros = {key: result[key] for key in ["macro_mode", "macro_preset", *nutrient_fields("percentage")]}
        macros.update({key: result[key].quantize(CENT, rounding=ROUND_HALF_UP) for key in GRAM_FIELDS})
        plans.append({
            "date": monday + timedelta(days=weekday - 1),
            "weekday": weekday,
            "day_type": "training" if weekday in days else "rest",
            "cycling_enabled": enabled,
            "base_calories": base,
            "adjusted_calories": calories,
            "calorie_difference": calories - base,
            "macro_targets": macros,
            "meals": split_meals(layout, weights, calories, result),
            "assumptions": result["assumptions"] + ASSUMPTIONS,
            "warnings": result["warnings"],
            "limitations": result["limitations"],
            "reference_slugs": result["reference_slugs"],
            "formula_version": VERSION,
        })
    return {
        "week_start": monday,
        "week_end": monday + timedelta(days=6),
        "training_day_count": len(days),
        "rest_day_count": 7 - len(days),
        "baseline_weekly_calories": base * 7,
        "planned_weekly_calories": sum(values),
        "average_daily_calories": sum(values) / 7,
        **{f"weekly_{key}": sum(day["macro_targets"][key] for day in plans) for key in GRAM_FIELDS},
        "days": plans,
        "warnings": list(dict.fromkeys(warning for day in plans for warning in day["warnings"])),
        "formula_version": VERSION,
    }
