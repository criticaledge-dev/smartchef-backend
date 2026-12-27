from decimal import Decimal

from .energy import measurement
from .target_constants import (
    AMDR, DEFAULT_PRESETS, KCAL_PER_GRAM, MACRO_VERSION, MAX_CALORIES, MIN_CALORIES,
    NUTRIENTS, PRESETS, TOLERANCE,
)


def nutrient_fields(unit):
    return [f"{name}_{unit}" for name in NUTRIENTS]


def checked_values(values, unit):
    if len(values) != 3 or None in values:
        raise ValueError(f"Supply all three nutrient values in {unit}.")
    low, high = (0, 100) if unit == "percentage" else (Decimal("0.01"), 1500)
    numbers = tuple(measurement(value, unit, low, high) for value in values)
    if unit == "percentage" and sum(numbers) != 100:
        raise ValueError("Macronutrient percentages must total exactly 100.")
    return numbers


def calculate_macros(calories, *, preset=None, percentages=None, grams=None):
    calories = measurement(calories, "target calories", MIN_CALORIES, MAX_CALORIES)
    if sum(value is not None for value in (preset, percentages, grams)) != 1:
        raise ValueError("Choose exactly one macronutrient input mode.")
    if grams is not None:
        grams = checked_values(grams, "grams")
        portions = [g * factor for g, factor in zip(grams, KCAL_PER_GRAM)]
        total = sum(portions)
        if abs(total - calories) > TOLERANCE:
            raise ValueError(
                f"Macros provide {total} kcal, target is {calories} kcal. "
                f"Revise grams or calories (tolerance {TOLERANCE} kcal)."
            )
        percentages = [part * 100 / total for part in portions]
    else:
        if preset is not None:
            if preset not in PRESETS:
                raise ValueError("Unknown macro preset.")
            percentages = PRESETS[preset]
        percentages = checked_values(percentages, "percentage")
        portions = [calories * p / 100 for p in percentages]
        grams = [part / factor for part, factor in zip(portions, KCAL_PER_GRAM)]
        total = sum(g * factor for g, factor in zip(grams, KCAL_PER_GRAM))

    warnings = [
        f"{name} is outside the adult AMDR ({low}–{high}%). This is a reference range, not a safety limit."
        for name, pct, (low, high) in zip(NUTRIENTS, percentages, AMDR) if not low <= pct <= high
    ]
    return {
        **dict(zip(nutrient_fields("grams"), grams)),
        **dict(zip(nutrient_fields("percentage"), percentages)),
        "reconstructed_energy_kcal": total,
        "energy_difference_kcal": total - calories,
        "warnings": warnings,
    }


def macro_plan(target, settings, dietary):
    mode = settings.macro_mode
    strict = set(dietary["hard"]["special_diets"]) if dietary else set()
    preferred = set(dietary["soft"]["special_diets"]) if dietary else set()
    unsupported = strict & {"ketogenic", "low_carb"}
    if unsupported:
        raise ValueError("No supported macro plan for strict diets: " + ", ".join(sorted(unsupported)))
    preset = None
    if mode == "automatic":
        preset = DEFAULT_PRESETS[target["goal"]]
        inputs = {"preset": preset}
    elif mode == "preset":
        preset = settings.macro_preset
        inputs = {"preset": preset}
    else:
        unit = "grams" if mode == "custom_grams" else "percentage"
        inputs = {unit if unit == "grams" else "percentages":
                  [getattr(settings, key) for key in nutrient_fields(unit)]}
    macros = calculate_macros(target["target_calories"], **inputs)
    warnings = target["warnings"] + macros.pop("warnings")
    matches = {
        "high_protein": macros["protein_percentage"] >= PRESETS["high_protein"][0],
        "low_fat": macros["fat_percentage"] <= PRESETS["low_fat"][2],
    }
    for diet in sorted(strict | preferred):
        if matches.get(diet):
            continue
        if diet in strict and diet in matches:
            raise ValueError(f"Macro distribution conflicts with strict {diet}. Review your settings.")
        if diet in strict:
            warnings.append(f"Strict {diet} still applies. Macros cannot verify food eligibility.")
        else:
            warnings.append(f"Preferred {diet} is not confirmed by this distribution.")
    return {
        **target, **macros, "macro_mode": mode, "macro_preset": preset,
        "warnings": warnings,
        "formula_version": MACRO_VERSION,
        "calculation_steps": {
            **target["calculation_steps"],
            "target_version": target["formula_version"],
            "kcal_per_gram": dict(zip(NUTRIENTS, KCAL_PER_GRAM)),
            "distribution": "grams × kcal_per_gram × 100 / reconstructed_energy_kcal"
                            if mode == "custom_grams" else "target_calories × percentage / 100 / kcal_per_gram",
            "reconstruction": "4 × protein_g + 4 × carbohydrate_g + 9 × fat_g (before display rounding)",
            "difference": "reconstructed_energy_kcal - target_calories",
            "tolerance_kcal": TOLERANCE,
        },
        "reference_slugs": {
            **target["reference_slugs"], "conversion": ["usda-fnic"],
            "amdr": ["health-canada-amdr", "health-canada-macronutrients"],
        },
        "assumptions": target["assumptions"] + [
            "Presets, goal mapping and matching rules (protein >=30%, fat <=20%) are SmartChef assumptions."
        ],
        "limitations": target["limitations"] + [
            "AMDRs are adult reference ranges. Nutrient totals do not verify dietary restrictions."
        ],
    }
