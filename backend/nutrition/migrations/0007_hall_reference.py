from django.db import migrations


def add_reference(apps, schema_editor):
    references = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    references.get_or_create(slug="hall-2011", defaults={
        "title": "Quantification of the effect of energy imbalance on bodyweight",
        "authors": "Hall KD, Sacks G, Chandramohan D, Chow CC, Wang YC, Gortmaker SL, Swinburn BA",
        "publication_year": 2011,
        "publisher": "Elsevier",
        "doi": "10.1016/S0140-6736(11)60812-X",
        "url": "https://pubmed.ncbi.nlm.nih.gov/21872751/",
        "description": "The Lancet 378(9793), 826–837. Dynamic adaptations affect weight trajectories.",
        "limitations": "Context for uncertainty only. SmartChef does not implement the Hall model.",
    })


class Migration(migrations.Migration):
    dependencies = [("nutrition", "0006_calculation_history")]
    operations = [migrations.RunPython(add_reference, migrations.RunPython.noop)]
