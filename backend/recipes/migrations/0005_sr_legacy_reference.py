from django.db import migrations


def register(apps, schema_editor):
    refs = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    refs.get_or_create(slug="usda-sr-legacy", defaults=dict(
        title="National Nutrient Database for Standard Reference, Legacy Release",
        authors="USDA Agricultural Research Service", publisher="USDA", publication_year=2018,
        url="https://fdc.nal.usda.gov/data-documentation.html#sr-legacy",
        description="April 2018 SR Legacy. Food composition per 100 g edible portion identified by FDC ID.",
        limitations="Preparation and portion variants matter. Missing measurements are unknown.",
    ))


class Migration(migrations.Migration):
    dependencies = [("recipes", "0004_sized_eggs")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
