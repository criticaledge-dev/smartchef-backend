from decimal import Decimal

DEFAULT_METHOD = "dri_2023"
METHODS = {"dri_2023": "DRI 2023 EER", "mifflin_activity": "Mifflin-St Jeor REE × activity"}
FORMULA_VERSION = "energy-1.0"

# SmartChef assumptions, not coefficients from the REE study or measured PAL.
MULTIPLIERS = {
    "sedentary": Decimal("1.20"),
    "light": Decimal("1.375"),
    "moderate": Decimal("1.55"),
    "active": Decimal("1.725"),
    "very_active": Decimal("1.90"),
}
ACTIVITY_MAPPING = {
    "sedentary": "inactive",
    "light": "low_active",
    "moderate": "active",
    "active": "active",
    "very_active": "very_active",
}

# Health Canada adult table: intercept, age, height (cm), weight (kg).
DRI = {
    "male": {
        "inactive": ("753.07", "10.83", "6.50", "14.10"),
        "low_active": ("581.47", "10.83", "8.30", "14.94"),
        "active": ("1004.82", "10.83", "6.52", "15.91"),
        "very_active": ("-517.88", "10.83", "15.61", "19.11"),
    },
    "female": {
        "inactive": ("584.90", "7.01", "5.72", "11.71"),
        "low_active": ("575.77", "7.01", "6.60", "12.14"),
        "active": ("710.25", "7.01", "6.54", "12.34"),
        "very_active": ("511.83", "7.01", "9.07", "12.56"),
    },
}
REE_OFFSET = {"male": 5, "female": -161}
REFERENCES = {
    "resting_energy_kcal": ["mifflin-1990"],
    "dri_eer_kcal": ["dri-2023", "health-canada-eer"],
    "activity_tdee_kcal": ["mifflin-1990"],
}
ASSUMPTIONS = [
    "SmartChef maps profile activity to DRI categories without measuring PAL.",
    "Activity multipliers are SmartChef approximations, not part of the Mifflin study.",
    "Age is in completed years. Meals and servings do not scale personal energy.",
]
LIMITATIONS = [
    "Estimates only, not medical advice or a prescription.",
    "Mifflin-St Jeor was derived from healthy adults aged 19–78.",
    "Individual activity and energy requirements may differ from these estimates.",
]
WARNINGS = [
    "Not suitable during pregnancy or breastfeeding. These conditions are not tracked by the profile.",
]
