from django.db import migrations

# Wheat remains an independent selection, including non-gluten wheat proteins.
GROUPS = {
    "gluten_cereals": ("Gluten içeren tahıllar", "Cereals containing gluten"),
    "crustaceans": ("Kabuklular", "Crustaceans"),
    "eggs": ("Yumurta", "Eggs"),
    "fish": ("Balık", "Fish"),
    "peanuts": ("Yer fıstığı", "Peanuts"),
    "soy": ("Soya", "Soybeans"),
    "milk": ("Süt", "Milk"),
    "tree_nuts": ("Sert kabuklu yemişler", "Tree nuts"),
    "celery": ("Kereviz", "Celery"),
    "mustard": ("Hardal", "Mustard"),
    "sesame": ("Susam", "Sesame"),
    "sulphites": ("Kükürt dioksit ve sülfitler", "Sulphur dioxide and sulphites"),
    "lupin": ("Acı bakla", "Lupin"),
    "molluscs": ("Yumuşakçalar", "Molluscs"),
}


def seed(apps, editor):
    rows = apps.get_model("profiles", "Allergy").objects.using(editor.connection.alias)
    for code, (tr, en) in {**GROUPS, "wheat": ("Buğday", "Wheat")}.items():
        rows.update_or_create(code=code, defaults=dict(name_tr=tr, name_en=en, is_group=code in GROUPS))


class Migration(migrations.Migration):
    dependencies = [("profiles", "0007_allergy_is_group_allergy_name_en_allergy_name_tr")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
