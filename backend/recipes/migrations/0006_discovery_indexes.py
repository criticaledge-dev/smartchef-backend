from django.contrib.postgres.indexes import GinIndex
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("recipes", "0005_sr_legacy_reference")]
    operations = [
        migrations.AddIndex(model_name="recipe", index=GinIndex(fields=[field], name=f"recipe_{field}_gin"))
        for field in ("meal_types", "categories", "tags")
    ] + [
        migrations.AddIndex(model_name="recipe", index=models.Index(
            fields=["name_" + lang, "id"], condition=models.Q(is_active=True), name="recipe_active_" + lang))
        for lang in ("en", "tr")
    ]
