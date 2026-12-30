from uuid import NAMESPACE_URL, uuid5

from django.db import migrations, models


def upgrade(apps, schema_editor):
    db = schema_editor.connection.alias
    refs = apps.get_model("nutrition", "ScientificReference").objects.using(db)
    for slug, title, publisher, url, description in [
        ("nist-us-fl-oz", "Handbook 130, IV A, page 42", "NIST",
         "https://www.nist.gov/system/files/documents/2025/12/23/2026_HB130-IV_A_UPLR-20251215.pdf#page=42",
         "One US fluid ounce corresponds to approximately 29.5735 ml."),
        ("fdc-whole-milk", "Whole milk, 3.25% milkfat, without added vitamins A and D", "USDA",
         "https://fdc.nal.usda.gov/food-details/172217/nutrients",
         "SR Legacy 2018-04, NDB 1211, portion 90103: 30.5 grams per US fluid ounce."),
        ("fdc-egg-large", "Egg, whole, raw, fresh", "USDA",
         "https://fdc.nal.usda.gov/food-details/171287/nutrients",
         "SR Legacy 2018-04, NDB 1123, portion 88374: 50 grams per large egg, edible contents."),
    ]:
        refs.get_or_create(slug=slug, defaults=dict(
            title=title, authors=publisher, publisher=publisher, url=url, description=description,
            limitations="Use only the specified unit, food variant and portion size."
        ))
    lines = apps.get_model("recipes", "RecipeIngredient").objects.using(db)
    for key, position in (("menemen", 5), ("spinach-eggs", 4)):
        lines.filter(recipe_id=uuid5(NAMESPACE_URL, "smartchef:recipe:" + key),
                     recipe__is_system=True, recipe__source="SmartChef", position=position,
                     ingredient__nutrition__source_name="USDA FoodData Central",
                     ingredient__nutrition__source_food_id="171287",
                     ingredient__nutrition__dataset_type="sr_legacy_food",
                     ingredient__nutrition__dataset_version="2018-04",
                     unit="piece", quantity=4, grams=None).update(unit="large_egg")


class Migration(migrations.Migration):
    dependencies = [("recipes", "0003_serving_units")]

    operations = [
        migrations.AlterField(
            model_name="recipeingredient", name="unit",
            field=models.CharField(choices=[("g", "Grams"), ("mg", "Mg"), ("kg", "Kg"), ("cl", "Cl"),
                                            ("L", "Litre"), ("dessert_tsp", "Dessert"), ("tea_glass", "Tea"),
                                            ("water_glass", "Water"), ("slice", "Slice"), ("clove", "Clove"),
                                            ("ml", "Millilitres"), ("piece", "Piece"), ("large_egg", "Large Egg"),
                                            ("cup", "Cup"), ("tbsp", "Tablespoon"), ("tsp", "Teaspoon"),
                                            ("pinch", "Pinch")], max_length=12),
        ),
        migrations.RunPython(upgrade, migrations.RunPython.noop),
    ]
