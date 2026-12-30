import csv
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Count, Exists, OuterRef

from ingredients.localization import normalize
from ingredients.models import LANGUAGES, Ingredient, IngredientAlias, IngredientNutrition, IngredientTranslation
from ingredients.usda import SOURCE

CATALOG = Path(__file__).resolve().parents[2] / "catalog.csv"


def load_catalog(path, dry):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream, strict=True))
    if not rows or set(rows[0]) != {"slug", "source_food_id", "tr", "en", "tr_aliases", "en_aliases"}:
        raise CommandError("Invalid catalog header or empty catalog.")
    slugs = Ingredient.objects.filter(slug__in=[row["slug"] for row in rows])
    demos = dict(slugs.values_list("slug", "pk"))
    sources = IngredientNutrition.objects.filter(source_name=SOURCE, source_food_id__in=[
        row["source_food_id"] for row in rows
    ])
    usda = dict(sources.values_list("source_food_id", "ingredient_id"))
    counts = Counter()
    seen = set()
    pending, changed, aliases = [], [], []
    ids = set(demos.values()) | set(usda.values())
    existing = {(t.ingredient_id, t.language_code): t for t in
                IngredientTranslation.objects.select_for_update().filter(ingredient_id__in=ids)}
    known = {(pk, lang, normalize(alias)) for pk, lang, alias in
             IngredientAlias.objects.filter(ingredient_id__in=ids).values_list(
                 "ingredient_id", "language_code", "alias")}
    for line, row in enumerate(rows, 2):
        if None in row or None in row.values() or not (row["slug"] or row["source_food_id"]):
            raise CommandError(f"Invalid catalog row {line}")
        pk = usda.get(row["source_food_id"]) or demos.get(row["slug"])
        if not pk:
            counts["unmatched"] += 1
            continue
        if pk in seen:
            raise CommandError(f"Duplicate ingredient on line {line}")
        seen.add(pk)
        for lang in LANGUAGES:
            name = row[lang].strip()
            if not normalize(name) or len(name) > 255:
                raise CommandError(f"Invalid name on line {line}")
            obj = existing.get((pk, lang))
            source = "generated" if lang == "tr" else "imported"
            if not obj:
                pending.append(IngredientTranslation(
                    ingredient_id=pk, language_code=lang, display_name=name,
                    normalized_name=normalize(name), translation_source=source,
                ))
            elif obj.translation_source in ("manual", "curated") or obj.verification_status != "pending":
                counts["protected"] += 1
            elif obj.display_name != name:
                obj.display_name = name
                obj.translation_source = source
                changed.append(obj)
            for alias in filter(None, map(str.strip, row[lang + "_aliases"].split(","))):
                norm = normalize(alias)
                if not norm or len(alias) > 255:
                    raise CommandError(f"Invalid alias on line {line}")
                key = pk, lang, norm
                if key not in known and norm != normalize(name):
                    aliases.append(IngredientAlias(ingredient_id=pk, language_code=lang, alias=alias,
                                                   normalized_alias=norm, source="curated"))
                    known.add(key)
    if not dry:
        IngredientTranslation.objects.bulk_create(pending, batch_size=500)
        for obj in changed:
            obj.save()
        IngredientAlias.objects.bulk_create(aliases, batch_size=500)
    return (f"created={len(pending)} updated={len(changed)} aliases={len(aliases)} "
            f"protected={counts['protected']} unmatched={counts['unmatched']}")


class Command(BaseCommand):
    help = "Manage the local bilingual ingredient catalog."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=["import", "coverage", "missing", "duplicates", "rebuild"])
        parser.add_argument("--catalog", default=CATALOG)
        parser.add_argument("--dry-run", action="store_true")

    @transaction.atomic
    def handle(self, action, catalog, dry_run, **kwargs):
        if dry_run:
            self.stdout.write("Dry run")
        if action == "import":
            try:
                self.stdout.write(load_catalog(catalog, dry_run))
            except (OSError, csv.Error, UnicodeError) as error:
                raise CommandError(str(error)) from error
        elif action == "rebuild":
            for model, raw, field in ((IngredientTranslation, "display_name", "normalized_name"),
                                      (IngredientAlias, "alias", "normalized_alias")):
                changed = []
                for obj in model.objects.select_for_update().all():
                    norm = normalize(getattr(obj, raw))
                    if norm != getattr(obj, field):
                        setattr(obj, field, norm)
                        changed.append(obj)
                if not dry_run:
                    model.objects.bulk_update(changed, [field], batch_size=500)
                self.stdout.write(f"{field}: {len(changed)}")
        elif action == "duplicates":
            groups = Counter((pk, lang, normalize(alias)) for pk, lang, alias in
                             IngredientAlias.objects.values_list("ingredient_id", "language_code", "alias"))
            duplicates = [key for key, count in groups.items() if count > 1]
            self.stdout.write(f"duplicate groups={len(duplicates)}")
            for key in duplicates:
                self.stdout.write(str(key))
        else:
            total = Ingredient.objects.count()
            for lang in LANGUAGES:
                translations = IngredientTranslation.objects.filter(language_code=lang)
                missing = Ingredient.objects.filter(~Exists(translations.filter(ingredient_id=OuterRef("pk"))))
                if action == "missing":
                    self.stdout.write(f"{lang} missing={missing.count()}")
                    for slug in missing.values_list("slug", flat=True):
                        self.stdout.write(slug)
                else:
                    statuses = dict(translations.order_by().values_list("verification_status").annotate(n=Count("pk")))
                    self.stdout.write(f"{lang}: {total - missing.count()}/{total} {statuses}")
            self.stdout.write(f"active aliases={IngredientAlias.objects.filter(is_active=True).count()}")
