from django.db import migrations


def remove_generic_possibilities(apps, schema_editor):
    # Preserve individual findings and any manual corrections.
    findings = apps.get_model("ingredients", "AllergenFinding").objects.using(schema_editor.connection.alias)
    candidates = findings.filter(status="may_contain", reviewed=False,
                                ingredient__assessment__origin="unknown",
                                ingredient__assessment__compound=True).select_related("ingredient__assessment")
    for finding in candidates:
        assessment = finding.ingredient.assessment
        key = f"{assessment.evidence} / compound / {finding.allergy_id} / "
        if (finding.explanation == key + "may_contain" and finding.source_id == assessment.source_id
                and finding.source_url == assessment.source_url):
            finding.status = "unknown"
            finding.explanation = key + "unknown"
            finding.save(using=schema_editor.connection.alias, update_fields=["status", "explanation"])


class Migration(migrations.Migration):
    dependencies = [("ingredients", "0007_review_scope")]
    operations = [migrations.RunPython(remove_generic_possibilities, migrations.RunPython.noop)]
