from django.db import migrations


CATALOGS = {
    "Allergy": (
        "milk eggs fish crustaceans molluscs tree_nuts peanuts wheat soy sesame "
        "celery mustard lupin sulphites"
    ),
    "Intolerance": "lactose gluten fructose histamine",
    "ReligiousRestriction": "halal kosher no_pork no_beef no_alcohol",
    "Cuisine": (
        "turkish italian mexican japanese chinese korean indian french greek "
        "mediterranean middle_eastern american thai spanish"
    ),
}


def populate(apps, schema_editor):
    for name, codes in CATALOGS.items():
        model = apps.get_model("profiles", name)
        model.objects.using(schema_editor.connection.alias).bulk_create(
            [model(code=code) for code in codes.split()], ignore_conflicts=True
        )


class Migration(migrations.Migration):
    dependencies = [("profiles", "0002_dietary_catalog")]
    operations = [migrations.RunPython(populate, migrations.RunPython.noop)]
