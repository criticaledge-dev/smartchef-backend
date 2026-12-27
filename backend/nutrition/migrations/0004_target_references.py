from django.db import migrations


SOURCES = [
    {
        "slug": "nice-ng246", "title": "Overweight and obesity management",
        "authors": "National Institute for Health and Care Excellence",
        "publisher": "NICE", "publication_year": 2025,
        "url": "https://www.nice.org.uk/guidance/ng246",
        "description": "NG246 sections 1.9 and 1.16 cover adult assessment and supervised low-energy diets.",
        "limitations": "Does not prescribe a universal percentage deficit or validate SmartChef limits.",
    },
    {
        "slug": "nhs-weight-gain", "title": "Healthy ways to gain weight",
        "authors": "NHS", "publisher": "NHS", "publication_year": None,
        "url": "https://www.nhs.uk/live-well/healthy-weight/managing-your-weight/healthy-ways-to-gain-weight/",
        "description": "Discusses gradual weight gain in adults.",
        "limitations": "No fixed percentage surplus. Review date is not publication year.",
    },
    {
        "slug": "slater-2019",
        "title": "Is an Energy Surplus Required to Maximize Skeletal Muscle Hypertrophy Associated With Resistance Training",
        "authors": "Slater GJ, Dieter BP, Marsh DJ, Helms ER, Shaw G, Iraki J",
        "publisher": "Frontiers Media SA", "publication_year": 2019,
        "doi": "10.3389/fnut.2019.00131", "url": "https://doi.org/10.3389/fnut.2019.00131",
        "description": "Review of energy surplus and muscle hypertrophy in resistance training.",
        "limitations": "The optimal surplus is uncertain. This review does not establish a 5% rule.",
    },
    {
        "slug": "health-canada-amdr",
        "title": "2015 Canadian Community Health Survey – Nutrition: A Reference Guide to Understanding and Using the Data",
        "authors": "Health Canada", "publisher": "Government of Canada", "publication_year": 2017,
        "url": "https://www.canada.ca/en/health-canada/services/food-nutrition/food-nutrition-surveillance/health-nutrition-surveys/canadian-community-health-survey-cchs/reference-guide-understanding-using-data-2015.html",
        "description": "Explains interpretation of acceptable macronutrient distribution ranges.",
        "limitations": "Survey guidance is not an individual clinical assessment.",
    },
    {
        "slug": "health-canada-macronutrients",
        "title": "Dietary reference intakes tables: Reference values for macronutrients",
        "authors": "Health Canada", "publisher": "Government of Canada", "publication_year": None,
        "url": "https://www.canada.ca/en/health-canada/services/food-nutrition/healthy-eating/dietary-reference-intakes/tables/reference-values-macronutrients.html",
        "description": "Adult AMDR for protein, carbohydrate and total fat, ages 19 and over.",
        "limitations": "Reference ranges do not validate specific presets or guarantee safety.",
    },
    {
        "slug": "usda-fnic", "title": "Food and Nutrition Information Center (FNIC)",
        "authors": "Food and Nutrition Information Center", "publisher": "USDA National Agricultural Library",
        "publication_year": None, "url": "https://www.nal.usda.gov/programs/fnic",
        "description": "General conversion factors for protein, carbohydrate and fat: 4, 4 and 9 kcal/g.",
        "limitations": "General factors are not a measurement of a specific food's energy content.",
    },
]


def seed(apps, schema_editor):
    references = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    for source in SOURCES:
        references.get_or_create(slug=source["slug"], defaults=source)


class Migration(migrations.Migration):
    dependencies = [("nutrition", "0003_target_settings")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
