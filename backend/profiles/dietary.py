from .models import (
    Allergy, Cuisine, DietMode, DietType, IngredientKind, Intolerance,
    ReligiousRestriction, SpecialDiet,
)

CATALOGS = {
    "allergies": Allergy,
    "intolerances": Intolerance,
    "religious_restrictions": ReligiousRestriction,
    "favorite_cuisines": Cuisine,
}
INGREDIENT_FIELDS = {f"{kind}_ingredients": kind for kind in IngredientKind.values}


def dietary_options():
    return {
        "diet_types": DietType.values,
        "special_diets": SpecialDiet.values,
        "special_diet_modes": DietMode.values,
        **{key: list(model.objects.values_list("code", flat=True)) for key, model in CATALOGS.items()},
    }


def ingredient_lists(preferences):
    groups = {field: [] for field in INGREDIENT_FIELDS}
    if preferences is not None:
        for choice in preferences.ingredient_choices.all():
            groups[f"{choice.kind}_ingredients"].append(choice.ingredient_id)
    return groups


def split_preferences(preferences):
    """Group stored choices without judging whether any recipe is safe."""
    hard = {}
    soft = {}
    if preferences.diet_type == DietType.FLEXITARIAN:
        soft["diet_type"] = preferences.diet_type
    elif preferences.diet_type != DietType.OMNIVORE:
        hard["diet_type"] = preferences.diet_type

    for field in CATALOGS:
        group = soft if field == "favorite_cuisines" else hard
        group[field] = list(getattr(preferences, field).values_list("code", flat=True))
    for field, ids in ingredient_lists(preferences).items():
        group = hard if field == "excluded_ingredients" else soft
        group[field] = ids
    hard["special_diets"] = []
    soft["special_diets"] = []
    for selection in preferences.special_diets.all():
        group = hard if selection.mode == DietMode.STRICT else soft
        group["special_diets"].append(selection.code)
    return {"hard": hard, "soft": soft}
