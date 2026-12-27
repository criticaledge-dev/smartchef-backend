from decimal import Decimal, InvalidOperation

from .constants import (
    ACTIVITY_MAPPING, ASSUMPTIONS, DEFAULT_METHOD, DRI, FORMULA_VERSION, LIMITATIONS,
    METHODS, MULTIPLIERS, REE_OFFSET, REFERENCES, WARNINGS,
)


def measurement(value, name, lower, upper):
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise ValueError(f"Invalid {name}.") from None
    if not number.is_finite() or not lower <= number <= upper:
        raise ValueError(f"Check {name}. SmartChef supports {lower}–{upper}.")
    return number


def calculate_energy(*, age, sex, height_cm, weight_kg, activity_level, method=DEFAULT_METHOD):
    """Return kcal/day using exact decimal arithmetic until JSON serialization."""
    if not isinstance(age, int) or not 19 <= age <= 120:
        raise ValueError("SmartChef supports adult profiles aged 19–120.")
    if sex not in REE_OFFSET:
        raise ValueError("These equations require a male or female profile value.")
    if activity_level not in ACTIVITY_MAPPING:
        raise ValueError("Invalid activity level.")
    if method not in METHODS:
        raise ValueError("Invalid energy method.")

    # Application input guards, not diagnostic cutoffs or equation coefficients.
    height = measurement(height_cm, "height (cm)", 100, 250)
    weight = measurement(weight_kg, "weight (kg)", 25, 350)
    if not 10 * height**2 <= weight * 10000 <= 90 * height**2:
        raise ValueError("Check the height and weight combination before calculating.")

    category = ACTIVITY_MAPPING[activity_level]
    multiplier = MULTIPLIERS[activity_level]
    offset = REE_OFFSET[sex]
    ree_terms = (10 * weight, Decimal("6.25") * height, -5 * age, offset)
    ree = sum(ree_terms)
    base, a, h, w = map(Decimal, DRI[sex][category])
    eer_terms = (base, -a * age, h * height, w * weight)
    eer = sum(eer_terms)
    tdee = ree * multiplier
    if min(ree, eer, tdee) <= 0:
        raise ValueError("Check profile inputs. No positive estimate available.")

    selected_key = "dri_eer_kcal" if method == "dri_2023" else "activity_tdee_kcal"
    results = {"resting_energy_kcal": ree, "dri_eer_kcal": eer, "activity_tdee_kcal": tdee}
    warnings = WARNINGS.copy()
    if age > 78:
        warnings.append("Age exceeds the original Mifflin study sample range.")
    return {
        **results,
        "selected_method": method,
        "selected_energy_kcal": results[selected_key],
        "difference_kcal": abs(eer - tdee),
        "activity_category": category,
        "calculation_inputs": {
            "age_years": age, "sex": sex, "height_cm": height, "weight_kg": weight,
            "activity_level": activity_level, "activity_multiplier": multiplier,
        },
        "calculation_steps": {
            "resting_energy_kcal": {"sum_terms": ree_terms},
            "dri_eer_kcal": {"sum_terms": eer_terms},
            "activity_tdee_kcal": {"factors": [ree, multiplier]},
            "selected_energy_kcal": selected_key,
            "difference_kcal": "Absolute difference between the two daily estimates.",
        },
        "formula": {
            "variables": "A = years, H = cm, W = kg. Results in kcal/day.",
            "resting_energy_kcal": f"10W + 6.25H - 5A {offset:+d}",
            "dri_eer_kcal": f"{base} - {a}A + {h}H + {w}W",
            "activity_tdee_kcal": "REE × SmartChef activity multiplier",
            "difference_kcal": "|EER - TDEE|",
        },
        "reference_slugs": {
            **REFERENCES, "selected_energy_kcal": REFERENCES[selected_key],
            "difference_kcal": REFERENCES["dri_eer_kcal"] + REFERENCES["activity_tdee_kcal"],
        },
        "assumptions": ASSUMPTIONS,
        "limitations": LIMITATIONS,
        "warnings": warnings,
        "formula_version": FORMULA_VERSION,
    }
