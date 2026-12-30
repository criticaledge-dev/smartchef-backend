from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import Case, Exists, F, Func, IntegerField, OuterRef, Q, Subquery, TextField, Value, When
from django.db.models.functions import Coalesce, Length, Lower, Trim

from .localization import normalize
from .models import IngredientAlias, IngredientTranslation

MATCHES = ("exact", "alias", "prefix", "partial", "fuzzy")


def localized(rows, lang):
    translations = IngredientTranslation.objects.filter(ingredient_id=OuterRef("pk"))
    requested = translations.filter(language_code=lang)
    rows = rows.select_related("category").annotate(
        translated=Subquery(requested.values("display_name")[:1])
    )
    if lang != "en":
        rows = rows.annotate(english=Subquery(translations.filter(language_code="en").values("display_name")[:1]))
    return rows


def original(field):
    # Normalize original names on the database side, including foods without translations.
    folded = Lower(Func(F(field), Value("İIıĞğÜüŞşÖöÇç"), Value("iiigguussoocc"),
                        function="translate", output_field=TextField()))
    return Trim(Func(folded, Value("[^[:alnum:]]+"), Value(" "), Value("g"),
                     function="regexp_replace", output_field=TextField()))


def ranked(rows, text, *, translated=True):
    query = normalize(text)
    if not query:
        return rows.none()
    rows = rows.alias(original=original("name"), code=original("slug"))
    translations = IngredientTranslation.objects.order_by()
    aliases = IngredientAlias.objects.filter(is_active=True)

    def names(lookup):
        translated = translations.filter(**{"normalized_name__" + lookup: query})
        return Q(**{"original__" + lookup: query}) | Q(pk__in=translated.values("ingredient_id"))

    def synonyms(lookup):
        matched = aliases.filter(**{"normalized_alias__" + lookup: query})
        return Q(pk__in=matched.values("ingredient_id"))

    def any_field(lookup):
        return names(lookup) | synonyms(lookup) | Q(**{"code__" + lookup: query})

    # Subqueries keep one row per food even if both languages and multiple aliases match.
    partial = any_field("contains")
    if " " in query:
        # Preserve DRF's multi-term search for original names and slugs, e.g. "rice raw".
        terms = Q()
        for term in dict.fromkeys(query.split()):
            terms &= Q(original__contains=term) | Q(code__contains=term)
        partial |= terms
    checks = [names("exact"), synonyms("exact"), any_field("startswith"), partial]
    if len(query) >= 4:
        # Keep the indexable % operator, then exclude weak pairs like chickpeas/chicken breast.
        def fuzzy_ids(items, field):
            return items.alias(score=TrigramSimilarity(field, query)).filter(
                **{field + "__trigram_similar": query}, score__gte=0.33
            ).values("ingredient_id")

        rows = rows.alias(original_score=TrigramSimilarity("original", query))
        fuzzy = (Q(original_score__gte=0.33)
                 | Q(pk__in=fuzzy_ids(translations, "normalized_name"))
                 | Q(pk__in=fuzzy_ids(aliases, "normalized_alias")))
        # Do not drop a qualifier such as "raw" when literal multi-word hits exist.
        if " " in query:
            fuzzy &= ~Exists(rows.filter(partial))
        checks.append(fuzzy)
    match = Case(*(When(test, then=position) for position, test in enumerate(checks)),
                 output_field=IntegerField())
    label = Coalesce("translated", "name") if translated else F("name")
    return rows.annotate(match_rank=match).filter(match_rank__isnull=False).order_by(
        "match_rank", Length(label), label, "pk"
    )
