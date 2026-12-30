from django.db import migrations


CATEGORIES = (
    "vegetables",
    "fruits",
    "grains",
    "legumes",
    "meat",
    "poultry",
    "seafood",
    "dairy",
    "eggs",
    "nuts_and_seeds",
    "oils_and_fats",
    "herbs_and_spices",
    "beverages",
    "sweeteners",
    "sauces_and_condiments",
    "bakery",
    "other",
)
DEMO = {
    "vegetables": "broccoli carrot garlic onion spinach tomato".split(),
    "fruits": "apple banana".split(),
    "grains": "brown-rice oats white-rice".split(),
    "legumes": "chickpeas red-lentils tofu".split(),
    "poultry": "chicken-breast".split(),
    "seafood": "salmon".split(),
    "dairy": "milk".split(),
    "eggs": "egg".split(),
    "nuts_and_seeds": "peanut".split(),
    "oils_and_fats": "olive-oil".split(),
}


def seed(apps, schema_editor):
    categories = apps.get_model("ingredients", "IngredientCategory").objects
    foods = apps.get_model("ingredients", "Ingredient").objects
    for slug in CATEGORIES:
        category, _ = categories.get_or_create(slug=slug, defaults={"name": slug.replace("_", " ").title()})
        foods.filter(slug__in=DEMO.get(slug, []), category=None).update(category=category)
    apps.get_model("nutrition", "ScientificReference").objects.get_or_create(
        slug="usda-fdc", defaults=dict(
            title="FoodData Central", authors="USDA Agricultural Research Service",
            publisher="U.S. Department of Agriculture", url="https://fdc.nal.usda.gov/",
            description="Food composition per 100 g. Public domain, CC0 1.0.",
            limitations="Values depend on the food and preparation. Missing amounts are unknown.",
        )
    )


class Migration(migrations.Migration):
    dependencies = [("ingredients", "0002_food_catalog"), ("nutrition", "0009_hydration_references")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
