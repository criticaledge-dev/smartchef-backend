from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP

from .macros import nutrient_fields

WEIGHTS = {
    2: {"lunch": 50, "dinner": 50},
    3: {"breakfast": 30, "lunch": 35, "dinner": 35},
    4: {"breakfast": 25, "lunch": 35, "afternoon_snack": 10, "dinner": 30},
    5: {"breakfast": 25, "morning_snack": 10, "lunch": 30, "afternoon_snack": 10, "dinner": 25},
    6: {"breakfast": 20, "morning_snack": 10, "lunch": 30, "afternoon_snack": 10,
        "dinner": 25, "evening_snack": 5},
}
CENT = Decimal("0.01")
GRAM_FIELDS = nutrient_fields("grams")
STALE = ("Custom percentages must match the current meals. PUT all current meals to "
         '/api/v1/nutrition/meal-distribution/ or PUT {"mode": "automatic"}.')


def precision(value):
    return Decimal(1).scaleb(min(-2, value.normalize().as_tuple().exponent))


def allocate(total, weights, unit=CENT):
    """Apportion display units by largest remainder, breaking ties in input order."""
    total = Decimal(total)
    denominator = sum(weights)
    quotas = [total * weight / denominator / unit for weight in weights]
    floors = [q.to_integral_value(rounding=ROUND_FLOOR) for q in quotas]
    remaining = int((total / unit).to_integral_value(rounding=ROUND_HALF_UP) - sum(floors))
    order = sorted(range(len(weights)), key=lambda i: quotas[i] - floors[i], reverse=True)
    for index in order[:remaining]:
        floors[index] += 1
    return [count * unit for count in floors]


def meal_layout(count, schedule, custom=None):
    if count not in WEIGHTS:
        raise ValueError("Choose 2–6 meals.")
    rows = schedule or [
        {"meal_type": name, "position": pos, "scheduled_time": None}
        for pos, name in enumerate(WEIGHTS[count], 1)
    ]
    names = [row["meal_type"] for row in rows]
    if len(names) != count or len(set(names)) != count or not set(names) <= WEIGHTS[6].keys():
        raise ValueError("Update your meal schedule to match the profile.")
    if custom is not None:
        if set(custom) != set(names):
            raise ValueError(STALE)
        weights = [custom[name] for name in names]
        if any(value <= 0 for value in weights) or sum(weights) != 100:
            raise ValueError("Use positive percentages totaling exactly 100.")
    else:
        weights = [WEIGHTS[count].get(name, WEIGHTS[6][name]) for name in names]
    percentages = allocate(100, weights)
    return {
        "mode": "custom" if custom is not None else "automatic",
        "meals": [dict(row, percentage=p) for row, p in zip(rows, percentages)],
    }, weights


def split_meals(layout, weights, calories, macros):
    rows = [row.copy() for row in layout["meals"]]
    for name in ["target_calories", *GRAM_FIELDS]:
        if name == "target_calories":
            values = allocate(calories, weights, precision(calories))
        else:
            values = allocate(macros[name], weights)
        for row, value in zip(rows, values):
            row[name] = value
    return rows
