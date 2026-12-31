"""Read only ingredient evidence. A missing row is never negative evidence."""
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.views import APIView

from profiles.models import Allergy

from .localization import language
from .models import AllergenFinding, Ingredient

YES, MAY, CLEAR, UNKNOWN = AllergenFinding.Status.values
LABELS = {
    YES: ("İçerir", "Contains"),
    MAY: ("İçerebilir", "May contain"),
    CLEAR: ("Bilinen bileşenlerde saptanmadı", "Not detected in known ingredients"),
    UNKNOWN: ("Bilinmiyor", "Unknown"),
}
WARNING = (
    "Bu değerlendirme gıda güvenliği garantisi vermez. Güncel ürün etiketini, bileşenleri ve çapraz bulaşmayı ayrıca kontrol edin.",
    "This screening cannot guarantee food safety. Check the current product label, ingredients and cross-contact separately.",
)


def evidence_rows():
    return Prefetch("allergen_findings", queryset=AllergenFinding.objects.select_related("source").order_by("allergy_id"))


def evidence_status(row):
    if not row:
        return UNKNOWN
    if row.status == CLEAR and not row.reviewed:
        return UNKNOWN
    if row.status == YES and not row.reviewed:
        return MAY
    return row.status


def localized_food(food, lang):
    labels = {t.language_code: t.display_name for t in food.translations.all()}
    return labels.get(lang) or labels.get("en") or food.name


def reference_list(slugs, lang):
    from nutrition.models import ScientificReference

    return [dict(slug=ref.slug, title=ref.title, url=ref.url, scope=ref.description,
                 verification_status="document_reviewed", limitations=ref.limitations)
            for ref in ScientificReference.objects.filter(slug__in=slugs).order_by("slug")]


class IngredientAllergens(APIView):
    def get(self, request, pk):
        if pk > 2**63 - 1:
            raise NotFound()
        lang = request.query_params.get("language", language(request)).lower().split("-")[0]
        if lang not in ("tr", "en"):
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"language": "Use tr or en."})
        item = get_object_or_404(Ingredient.objects.filter(is_active=True).select_related(
            "assessment__source").prefetch_related("translations", evidence_rows()), pk=pk)
        assessment = getattr(item, "assessment", None)
        lookup = {finding.allergy_id: finding for finding in item.allergen_findings.all()}
        refs = {"eu-annex-ii", "tgk-allergens"}
        if assessment:
            refs.add(assessment.source.slug)
        rows = []
        for allergy in Allergy.objects.all():
            row = lookup.get(allergy.code)
            status = evidence_status(row)
            if row:
                refs.add(row.source.slug)
            label = LABELS[status][lang == "en"]
            rows.append(dict(
                code=allergy.code, is_group=allergy.is_group, name=getattr(allergy, "name_" + lang) or allergy.code,
                status=status, explanation=label, reviewed=bool(row and row.reviewed),
                evidence=row.explanation if row else None, source=row.source.slug if row else None,
                source_url=row.source_url if row else None,
            ))
        return Response(dict(
            ingredient_id=pk, name=localized_food(item, lang), language=lang, allergens=rows,
            origin=assessment.origin if assessment else "unknown",
            compound=assessment.compound if assessment else None,
            source_url=assessment.source_url if assessment else None,
            reviewed=bool(assessment and assessment.reviewed), cross_contact="unknown",
            references=reference_list(refs, lang), warnings=[WARNING[lang == "en"]],
        ))
