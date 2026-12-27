from django.db import migrations
from django.db.models import Q


SOURCES = [
    {
        "slug": "who-healthy-diet", "title": "Healthy diet",
        "authors": "World Health Organization", "publisher": "World Health Organization",
        "publication_year": 2026, "url": "https://www.who.int/news-room/fact-sheets/detail/healthy-diet",
        "description": "Adult references for dietary fibre, sodium, saturated fat and free sugars.",
        "limitations": "General population guidance. Sodium mass is not salt mass.",
    },
    {
        "slug": "fda-added-sugars", "title": "Added Sugars on the Nutrition Facts Label",
        "authors": "U.S. Food and Drug Administration", "publisher": "U.S. Food and Drug Administration",
        "publication_year": None, "url": "https://www.fda.gov/food/nutrition-facts-label/added-sugars-nutrition-facts-label",
        "description": "Distinguishes added and total sugars and describes an added sugars energy limit.",
        "limitations": "US labeling context. Total sugars have no assigned daily value.",
    },
    {
        "slug": "efsa-water-2010", "title": "Scientific Opinion on Dietary Reference Values for water",
        "authors": "EFSA Panel on Dietetic Products, Nutrition, and Allergies (NDA)",
        "publisher": "European Food Safety Authority", "publication_year": 2010,
        "doi": "10.2903/j.efsa.2010.1459", "url": "https://doi.org/10.2903/j.efsa.2010.1459",
        "description": "EFSA Journal 8(3), 1459. Total water includes beverages and moisture from food.",
        "limitations": "Not a drinking-water goal. Reference conditions include moderate temperature and activity.",
    },
]


def seed(apps, schema_editor):
    references = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    for item in SOURCES:
        match = Q(slug=item["slug"]) | Q(url=item["url"])
        if item.get("doi"):
            match |= Q(doi__iexact=item["doi"])
        if not references.filter(match).exists():
            references.create(**item)


class Migration(migrations.Migration):
    dependencies = [("nutrition", "0008_hydration")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
