from django.db import migrations


def update_scope(apps, schema_editor):
    alias = schema_editor.connection.alias
    refs = apps.get_model("nutrition", "ScientificReference").objects.using(alias)
    refs.filter(slug="tgk-allergens", url__contains="tekirdag.tarimorman.gov.tr").update(
        url="https://ordu.tarimorman.gov.tr/Belgeler/G%C4%B1da%20ve%20Yem/GIDA%20ET%C4%B0KETLEME%20VE%20T%C3%9CKET%C4%B0C%C4%B0LER%C4%B0%20B%C4%B0LG%C4%B0LEND%C4%B0RME%20Y%C3%96NETMEL%C4%B0%C4%9E%C4%B0%20HAKKINDA%20KILAVUZ.pdf")
    refs.get_or_create(slug="hak-scope", defaults=dict(
        title="Akredite kuruluşlar", authors="Helal Akreditasyon Kurumu", publisher="HAK",
        url="https://www.hak.gov.tr/akredite-kuruluslar",
        description="Accreditation and certification scope.",
        limitations="No individual product certification inferred.",
    ))
    # No specific trace risk can be attributed to an unidentified product.
    findings = apps.get_model("ingredients", "AllergenFinding").objects.using(alias)
    for finding in findings.filter(reviewed=False, status="may_contain", explanation__contains=" / unresolved / "):
        finding.status = "unknown"
        finding.explanation = finding.explanation.removesuffix("may_contain") + "unknown"
        finding.save(using=alias, update_fields=["status", "explanation"])


class Migration(migrations.Migration):
    dependencies = [("ingredients", "0006_allergen_references")]
    operations = [migrations.RunPython(update_scope, migrations.RunPython.noop)]
