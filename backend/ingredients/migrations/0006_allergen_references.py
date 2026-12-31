from django.db import migrations

SOURCES = [
    ("tgk-allergens", "Gıda Etiketleme ve Tüketicileri Bilgilendirme Kılavuzu",
     "Tarım ve Orman Bakanlığı",
     "https://tekirdag.tarimorman.gov.tr/Lists/Duyuru/Attachments/218/160822%20%281%29.pdf#page=13",
     "Turkish allergen disclosure guidance and emphasis of ingredient names."),
    ("eu-annex-ii", "Regulation 1169/2011 Annex II and Annex XIV", "European Union",
     "https://eur-lex.europa.eu/eli/reg/2011/1169/oj/eng",
     "Fourteen declarable groups, exceptions and energy conversion factors."),
    ("eu-gluten", "Regulation 828/2014, Annex", "European Union",
     "https://eur-lex.europa.eu/eli/reg_impl/2014/828/oj",
     "Gluten-free conditions and special requirements for oats."),
    ("eu-composition", "Regulation 1924/2006, Annex", "European Union",
     "https://eur-lex.europa.eu/eli/reg/2006/1924/oj",
     "High protein and low fat screens for solid foods."),
    ("diet-patterns", "Vegetarian diet: How to get the best nutrition", "Mayo Clinic",
     "https://www.mayoclinic.org/healthy-lifestyle/nutrition-and-healthy-eating/in-depth/vegetarian-diet/art-20046446",
     "Vegetarian variants and flexible dietary patterns."),
    ("milk-protein", "Milk allergy", "Cambridge University Hospitals NHS",
     "https://www.cuh.nhs.uk/patient-information/milk-allergy/",
     "Milk proteins and lactose-free dairy."),
    ("kosher-inputs", "Kosher-sensitive ingredients in the dairy industry", "OU Kosher",
     "https://oukosher.org/blog/news/kosher-sensitive-ingredients-in-the-dairy-industry/",
     "Uncertain origins of enzymes and gelatin."),
    ("pasta-standard", "21 CFR 139.110 Macaroni products", "US FDA",
     "https://www.law.cornell.edu/cfr/text/21/139.110",
     "Conventional wheat pasta ingredients. Product formulations vary."),
    ("yogurt-standard", "21 CFR 131.200 Yogurt", "US FDA",
     "https://www.law.cornell.edu/cfr/text/21/131.200",
     "Dairy origin of standard yogurt."),
]


def register(apps, editor):
    rows = apps.get_model("nutrition", "ScientificReference").objects.using(editor.connection.alias)
    for slug, title, publisher, url, scope in SOURCES:
        rows.get_or_create(slug=slug, defaults=dict(
            title=title, authors=publisher, publisher=publisher, url=url, description=scope,
            limitations="Document reviewed for scope only. Check current labels and cross-contact separately.",
        ))


class Migration(migrations.Migration):
    dependencies = [("ingredients", "0005_foodassessment_allergenfinding"),
                    ("profiles", "0008_allergen_groups"), ("recipes", "0005_sr_legacy_reference")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
