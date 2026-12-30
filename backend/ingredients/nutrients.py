from decimal import Decimal, InvalidOperation, localcontext

NUTRIENTS = (
    "energy_kcal",
    "protein_g",
    "carbohydrate_g",
    "fat_g",
    "dietary_fiber_g",
    "total_sugars_g",
    "added_sugars_g",
    "saturated_fat_g",
    "sodium_mg",
    "potassium_mg",
    "calcium_mg",
    "iron_mg",
    "magnesium_mg",
    "phosphorus_mg",
    "zinc_mg",
    "vitamin_a_ug",
    "vitamin_c_mg",
    "vitamin_d_ug",
    "vitamin_e_mg",
    "vitamin_b6_mg",
    "vitamin_b12_ug",
    "folate_ug",
    "cholesterol_mg",
    "water_g",
)


def calculate_ingredient_nutrition(ingredient, quantity_grams):
    try:
        grams = Decimal(str(quantity_grams))
    except (InvalidOperation, ValueError):
        raise ValueError("Invalid grams.") from None
    if not grams.is_finite() or grams < 0:
        raise ValueError("Use a finite nonnegative quantity.")
    facts = getattr(ingredient, "nutrition", None)
    with localcontext() as ctx:
        ctx.prec = max(ctx.prec, 14 + len(grams.as_tuple().digits))
        return {key: None if (value := getattr(facts, key, None)) is None else value * grams / 100
                for key in NUTRIENTS}
