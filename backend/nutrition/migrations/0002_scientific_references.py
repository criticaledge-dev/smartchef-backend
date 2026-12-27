from django.db import migrations


SOURCES = [
    {
        "slug": "mifflin-1990",
        "title": "A new predictive equation for resting energy expenditure in healthy individuals",
        "authors": "Mifflin MD, St Jeor ST, Hill LA, Scott BJ, Daugherty SA, Koh YO",
        "publication_year": 1990,
        "publisher": "Elsevier",
        "doi": "10.1093/ajcn/51.2.241",
        "url": "https://pubmed.ncbi.nlm.nih.gov/2305711/",
        "description": "Simplified REE equations. The American Journal of Clinical Nutrition 51(2), 241–247.",
        "limitations": "Healthy participants aged 19–78. Does not provide the SmartChef activity multipliers.",
    },
    {
        "slug": "dri-2023",
        "title": "Dietary Reference Intakes for Energy",
        "authors": "National Academies of Sciences, Engineering, and Medicine",
        "publication_year": 2023,
        "publisher": "The National Academies Press",
        "doi": "10.17226/26818",
        "url": "https://doi.org/10.17226/26818",
        "description": "Reference framework for estimates of daily energy requirements.",
        "limitations": "Estimates depend on the population, life stage and activity classification.",
    },
    {
        "slug": "health-canada-eer",
        "title": "Dietary reference intakes tables: Equations to estimate energy requirement",
        "authors": "Health Canada",
        "publication_year": None,
        "publisher": "Government of Canada",
        "doi": "",
        "url": (
            "https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/"
            "dietary-reference-intakes/tables/equations-estimate-energy-requirement.html"
        ),
        "description": "Coefficients for eight adult EER equations by sex and activity category.",
        "limitations": "Only the standard adult table is used. The profile activity mapping is a SmartChef assumption.",
    },
]


def seed(apps, schema_editor):
    references = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    for source in SOURCES:
        references.get_or_create(slug=source["slug"], defaults=source)


class Migration(migrations.Migration):
    dependencies = [("nutrition", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
