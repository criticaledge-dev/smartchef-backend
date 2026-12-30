from django.db import migrations, models


def references(apps, schema_editor):
    refs = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    for slug, title, publisher, url, description in (
        ("nist-kitchen", "Metric Kitchen: Cooking Measurement Equivalencies", "NIST",
         "https://www.nist.gov/pml/owm/metric-si/metric-kitchen/metric-kitchen-cooking-measurement-equivalencies",
         "US cooking approximations: 240, 15 and 5 ml for cup, tablespoon and teaspoon."),
        ("tr-kitchen", "Ölçü Tablosu", "Dr. Oetker",
         "https://www.droetker.com.tr/fikir/dengeli-beslenme/olcu-tablosu",
         "Household examples: water glass 200 ml, tea glass 100 ml, tablespoon 10 ml, dessert spoon 5 ml."),
        ("tr-spoon", "Mutfak Ölçüleri", "Lezzet", "https://www.lezzet.com.tr/p/mutfak-olculeri",
         "Tea spoon example: 2.5 ml."),
    ):
        refs.get_or_create(slug=slug, defaults=dict(
            title=title, authors=publisher, publisher=publisher, url=url, description=description,
            limitations="Household measures vary. Volume alone does not establish food mass.",
        ))


class Migration(migrations.Migration):
    dependencies = [("recipes", "0002_interactions"), ("nutrition", "0009_hydration_references")]

    operations = [
        migrations.AlterField(
            model_name="recipeingredient", name="unit",
            field=models.CharField(choices=[("g", "Grams"), ("mg", "Mg"), ("kg", "Kg"), ("cl", "Cl"),
                                            ("L", "Litre"), ("dessert_tsp", "Dessert"), ("tea_glass", "Tea"),
                                            ("water_glass", "Water"), ("slice", "Slice"), ("clove", "Clove"),
                                            ("ml", "Millilitres"), ("piece", "Piece"), ("cup", "Cup"),
                                            ("tbsp", "Tablespoon"), ("tsp", "Teaspoon"), ("pinch", "Pinch")],
                                   max_length=12),
        ),
        migrations.RunPython(references, migrations.RunPython.noop),
    ]
