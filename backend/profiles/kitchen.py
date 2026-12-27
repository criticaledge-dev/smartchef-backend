STUDENT_SIGNALS = (
    "prefer_low_cost",
    "prefer_short_preparation",
    "prefer_fewer_ingredients",
    "prefer_minimal_cleanup",
    "prefer_available_inventory",
    "prefer_batch_cooking",
)


def split_kitchen_preferences(kitchen):
    """Return kitchen constraints separately from all dietary restrictions."""
    hard = {}
    for field in ("max_prep_minutes", "max_cooking_minutes"):
        limit = getattr(kitchen, field)
        if limit is not None:
            hard[field] = limit
    if kitchen.daily_budget is not None:
        hard.update(daily_budget=kitchen.daily_budget, currency=kitchen.currency)
    if kitchen.equipment_known:
        hard["available_equipment"] = list(kitchen.available_equipment.values_list("code", flat=True))

    soft = {
        "cooking_skill": kitchen.cooking_skill,
        "student_mode": kitchen.student_mode,
        "minimal_cleanup": kitchen.minimal_cleanup,
        "meal_prep_enabled": kitchen.meal_prep_enabled,
        "meal_prep_days": kitchen.meal_prep_days,
    }
    if kitchen.student_mode:
        soft.update(dict.fromkeys(STUDENT_SIGNALS, True))
    return {"hard": hard, "soft": soft}
