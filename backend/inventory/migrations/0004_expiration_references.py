"""Official date-marking rules. No inferred shelf life."""
from django.db import migrations


REFERENCES = [
    ("tgk-date-marking", "Türk Gıda Kodeksi Gıda Etiketleme ve Tüketicileri Bilgilendirme Yönetmeliği",
     "T.C. Tarım ve Orman Bakanlığı", 2017,
     "https://isparta.tarimorman.gov.tr/Belgeler/Haber/2019/G%C4%B1da%20Etiketleme%20Y%C3%B6netmeli%C4%9Fi%20Bilgilendirme%20Toplant%C4%B1s%C4%B1%20D%C3%BCzenlendi/T%C3%BCrk%20G%C4%B1da%20Kodeksi%20G%C4%B1da%20Etiketleme%20ve%20T%C3%BCketicileri%20Bilgilendirme%20Y%C3%B6netmeli%C4%9Fi.pdf",
     "Madde 27–28, Ek-7. Son tüketim tarihi, tavsiye edilen tüketim tarihi ve muhafaza koşulları."),
    ("ministry-stt-tett", "Gıda Etiketlerinin Önemi, İsrafa Karşı STT ve TETT Kavramlarının Farkı",
     "T.C. Tarım ve Orman Bakanlığı, Kırklareli İl Müdürlüğü", None,
     "https://kirklareli.tarimorman.gov.tr/Haber/2079/Gida-Etiketlerinin-Onemi-Israfa-Karsi-Stt-Ve-Tett-Kavramlarinin-Farki",
     "STT sonrası tüketmeme uyarısı ve TETT'nin ürün kalitesi ile saklama koşulları açısından anlamı."),
    ("eu-date-marking", "Regulation (EU) No 1169/2011, Articles 24–25 and Annex X",
     "European Parliament and Council of the European Union", 2011,
     "https://eur-lex.europa.eu/eli/reg/2011/1169/2025-04-01/eng/pdf#page=18",
     "Use-by and minimum durability dates, storage and post-opening instructions."),
]


def register(apps, schema_editor):
    rows = apps.get_model("nutrition", "ScientificReference").objects.using(schema_editor.connection.alias)
    for slug, title, publisher, year, url, description in REFERENCES:
        rows.get_or_create(slug=slug, defaults=dict(
            title=title, authors=publisher, publisher=publisher, publication_year=year,
            url=url, description=description,
            limitations="No product-specific shelf life or safety guarantee. Ürüne özel raf ömrü veya güvenlik garantisi vermez.",
        ))


class Migration(migrations.Migration):
    dependencies = [("inventory", "0003_expiration_reminders"), ("nutrition", "0009_hydration_references")]
    operations = [migrations.RunPython(register, migrations.RunPython.noop)]
