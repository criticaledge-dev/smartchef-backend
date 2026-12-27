from decimal import Decimal

from .energy import calculate_energy, measurement
from .target_constants import (
    ADJUSTMENTS, CALORIE_MODES, GOAL_SOURCES, MAX_CALORIES, MIN_CALORIES, TARGET_VERSION,
)


def calorie_target(selected_energy_kcal, goal, calorie_mode="automatic", manual_calories=None):
    if goal not in ADJUSTMENTS or calorie_mode not in CALORIE_MODES:
        raise ValueError("Invalid goal or calorie mode.")
    energy = measurement(selected_energy_kcal, "daily energy", Decimal("0.01"), 10000)
    if calorie_mode == "manual":
        target = measurement(manual_calories, "manual kcal/day", MIN_CALORIES, MAX_CALORIES)
    else:
        target = energy * (1 + ADJUSTMENTS[goal])
        if not MIN_CALORIES <= target <= MAX_CALORIES:
            raise ValueError("Automatic target outside SmartChef limits. Review with a qualified professional.")
    return target


def calculate_target(profile, settings):
    energy = calculate_energy(
        age=profile.age, sex=profile.sex, height_cm=profile.height_cm,
        weight_kg=profile.current_weight_kg, activity_level=profile.activity_level,
        method=settings.preferred_energy_method,
    )
    base = energy["selected_energy_kcal"]
    goal = profile.goal
    automatic = settings.calorie_mode == "automatic"
    weight = profile.current_weight_kg
    desired = profile.target_weight_kg
    warnings = list(energy["warnings"])
    if desired is not None and (
        (goal == "lose_weight" and desired >= weight)
        or (goal == "gain_weight" and desired <= weight)
        or (goal == "build_muscle" and desired < weight)
        or (goal == "maintain" and desired != weight)
    ):
        message = "Target weight conflicts with the profile goal. Review goal and target_weight_kg."
        if automatic and goal != "maintain":
            raise ValueError(message)
        warnings.append(message)
    if automatic and goal != "maintain":
        if profile.age > 78:
            raise ValueError("Automatic weight changes are outside the supported age range (19–78).")
        minimum_weight = Decimal("18.5") * (profile.height_cm / 100) ** 2
        if goal == "lose_weight" and (weight <= minimum_weight or
                                       (desired is not None and desired < minimum_weight)):
            raise ValueError("Weight loss is outside SmartChef's supported range. Seek individual advice.")
    target = calorie_target(base, goal, settings.calorie_mode, settings.manual_calories)
    delta = target - base
    if not automatic and ((goal == "lose_weight" and delta >= 0)
                          or (goal in ("gain_weight", "build_muscle") and delta <= 0)
                          or (goal == "maintain" and delta != 0)):
        warnings.append("Manual calories differ from the direction of the selected goal.")
    warnings.append("Not suitable for special medical conditions. Seek individualized professional guidance.")
    return {
        "selected_energy_kcal": base,
        "energy_method": energy["selected_method"],
        "goal": goal,
        "calorie_mode": settings.calorie_mode,
        "adjustment_percentage": ADJUSTMENTS[goal] * 100 if automatic else delta * 100 / base,
        "adjustment_kcal": delta,
        "target_calories": target,
        "calculation_steps": {
            "base": energy["formula"]["dri_eer_kcal" if energy["selected_method"] == "dri_2023"
                                      else "activity_tdee_kcal"],
            "target": "selected_energy_kcal × (1 + adjustment_percentage / 100)" if automatic
                      else "manual_calories; adjustment_percentage = 100 × (manual_calories - base) / base",
            "energy_version": energy["formula_version"],
        },
        "reference_slugs": {
            "selected_energy_kcal": energy["reference_slugs"]["selected_energy_kcal"],
            "goal_context": GOAL_SOURCES[goal],
            "low_energy_context": ["nice-ng246"],
        },
        "assumptions": energy["assumptions"] + [
            "Goal rates and input limits are SmartChef product assumptions, not clinical guidance."
        ],
        "limitations": energy["limitations"] + ["Medical conditions are not screened by the profile."],
        "warnings": warnings,
        "formula_version": TARGET_VERSION,
    }
