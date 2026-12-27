from decimal import Decimal

TARGET_VERSION = "calorie-target-1.0"
MACRO_VERSION = "macros-1.0"
ADJUSTMENTS = {
    "lose_weight": Decimal("-0.10"),
    "maintain": Decimal("0"),
    "gain_weight": Decimal("0.10"),
    "build_muscle": Decimal("0.05"),
}
GOAL_SOURCES = {
    "lose_weight": ["nice-ng246"],
    "maintain": [],
    "gain_weight": ["nhs-weight-gain"],
    "build_muscle": ["slater-2019"],
}
CALORIE_MODES = ("automatic", "manual")
MACRO_MODES = ("automatic", "preset", "custom_percentage", "custom_grams")
NUTRIENTS = ("protein", "carbohydrate", "fat")
KCAL_PER_GRAM = (4, 4, 9)
AMDR = ((10, 35), (45, 65), (20, 35))
PRESETS = {
    "balanced": (20, 50, 30),
    "high_protein": (30, 45, 25),
    "low_fat": (25, 55, 20),
    "high_carb": (20, 60, 20),
}
DEFAULT_PRESETS = {
    "maintain": "balanced", "lose_weight": "balanced",
    "gain_weight": "balanced", "build_muscle": "high_protein",
}
TOLERANCE = Decimal("0.10")
MIN_CALORIES = Decimal("1200.01")
MAX_CALORIES = Decimal("6000")
