"""Apply a finite identity review. New FDC IDs never inherit a rule by substring."""
import csv
from collections import Counter
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ingredients.models import AllergenFinding, FoodAssessment, Ingredient
from ingredients.usda import DATASET, SOURCE, VERSION
from nutrition.models import ScientificReference
from profiles.models import Allergy

REVIEW = Path(__file__).resolve().parents[2] / "identity_review.csv"
CORE = {
    "plant": ("plant", ""), "mineral": ("other", ""), "honey": ("honey", ""),
    "eggs": ("egg", "eggs"), "meat": ("meat", ""), "pork": ("meat", ""), "beef": ("meat", ""),
    "milk": ("milk", "milk"), "butter": ("milk", "milk"), "cheese": ("milk", "milk"),
    "yogurt": ("milk", "milk"), "soy": ("plant", "soy"), "wheat": ("plant", "gluten_cereals wheat"),
    "cereal": ("plant", "gluten_cereals"), "lupin": ("plant", "lupin"),
    "peanuts": ("plant", "peanuts"), "sesame": ("plant", "sesame"), "mustard": ("plant", "mustard"),
    "fish": ("fish", "fish"), "crustaceans": ("shellfish", "crustaceans"),
    "molluscs": ("shellfish", "molluscs"), "tree_nuts": ("plant", "tree_nuts"),
    "celery": ("plant", "celery"), "animal": ("animal", ""), "fish_oil": ("fish", "fish"),
    "nut_oil": ("plant", "tree_nuts"), "wheat_oil": ("plant", "wheat"),
    "grain_oil": ("plant", ""), "bread": ("plant", "wheat gluten_cereals"),
    "pasta": ("plant", "wheat gluten_cereals"), "egg_pasta": ("egg", "eggs"),
    "egg_mix": ("egg", "eggs"), "milk_mix": ("milk", "milk"), "cheese_mix": ("milk", "milk"),
    "fish_mix": ("fish", "fish"), "nut_mix": ("plant", "tree_nuts"), "oyster": ("shellfish", "molluscs"),
    "cereal_mix": ("plant", "gluten_cereals"), "pork_mix": ("meat", ""), "beef_mix": ("meat", ""),
    "meat_mix": ("meat", ""), "alcohol": ("unknown", ""), "gf_pasta": ("plant", ""),
    "extract": ("unknown", ""), "vinegar": ("unknown", ""), "malt": ("plant", ""),
    "unknown_milk": ("unknown", ""), "compound": ("unknown", ""), "unresolved": ("unknown", ""),
    "soy_possible": ("unknown", ""), "fish_possible": ("unknown", ""), "egg_possible": ("unknown", ""),
}
POSSIBLE = {
    "chocolate": "milk soy tree_nuts peanuts", "soy_possible": "soy wheat gluten_cereals",
    "egg_possible": "eggs", "fish_possible": "fish", "pasta": "eggs", "bread": "milk eggs soy sesame",
    "grain_oil": "gluten_cereals", "wheat_oil": "gluten_cereals", "malt": "gluten_cereals",
    "alcohol": "sulphites", "vinegar": "sulphites", "egg_pasta": "wheat gluten_cereals",
    "compound": "", "cereal_mix": "wheat",
    "unresolved": "", "gf_pasta": "", "extract": "",
}
COMPLEX = set(POSSIBLE) | {key for key in CORE if key.endswith("_mix")} | {
    "oyster", "cheese", "yogurt", "fish_oil", "nut_oil", "egg_mix", "unknown_milk",
}
STANDARD = {"pasta": "pasta-standard", "yogurt": "yogurt-standard"}


def review(food, record, role, refs, groups):
    origin, definite = CORE[role]
    compound = role in COMPLEX
    source = refs["usda-sr-legacy"] if record else refs["eu-annex-ii"]
    url = record.source_url if record else source.url
    name = record.source_description if record else food.name
    flags = {}
    if role in ("beef", "pork", "alcohol", "beef_mix", "pork_mix"):
        flags[role.removesuffix("_mix")] = "contains"
    if role in ("milk", "yogurt"):
        flags["lactose"] = "contains"
    if role in ("cheese", "cheese_mix", "butter", "milk_mix"):
        flags["lactose"] = "unknown"
    if role in ("cheese", "cheese_mix"):
        flags["rennet"] = "unknown"
    if role == "gf_pasta":
        flags["gluten"] = "unknown"
    if role in ("extract", "vinegar"):
        flags["alcohol"] = "unknown"
    assessment = FoodAssessment(
        ingredient=food, origin=origin, compound=compound, flags=flags, source=source,
        source_url=url, evidence=name, reviewed=role not in ("unresolved", "unknown_milk"),
    )
    findings = []
    for code in groups:
        status = "unknown"
        if code in definite.split():
            status = "contains"
        elif code in POSSIBLE.get(role, "").split():
            status = "may_contain"
        elif not compound and origin != "unknown" and code != "sulphites":
            status = "not_detected_in_known_ingredients"
        ref = refs[STANDARD[role]] if role in STANDARD and status == "contains" else source
        findings.append(AllergenFinding(
            ingredient=food, allergy_id=code, status=status, source=ref,
            source_url=ref.url if ref != source else url, reviewed=status in ("contains", "not_detected_in_known_ingredients"),
            explanation=f"{name} / {role} / {code} / {status}",
        ))
    return assessment, findings


class Command(BaseCommand):
    help = "Apply curated identification rules to the local ingredient catalog without overwriting existing evidence."

    @transaction.atomic
    def handle(self, **options):
        with REVIEW.open(encoding="utf-8") as stream:
            rules = {r["key"]: r for r in csv.DictReader(stream)}
        groups = list(Allergy.objects.filter(is_group=True).values_list("code", flat=True)) + ["wheat"]
        if len(groups) != 15:
            raise CommandError("Run migrations before reviewing the catalog.")
        refs = {r.slug: r for r in ScientificReference.objects.all()}
        existing = set(FoodAssessment.objects.values_list("ingredient_id", flat=True))
        pending, evidence = [], []
        for food in Ingredient.objects.select_related("nutrition").order_by("id"):
            if food.pk in existing:
                continue
            info = getattr(food, "nutrition", None)
            if info and (info.source_name, info.dataset_type, info.dataset_version) != (SOURCE, DATASET, VERSION):
                continue
            key = "fdc:" + info.source_food_id if info else "demo:" + food.slug
            row = rules.get(key)
            if not row or row["description"] != food.name:
                continue
            item, findings = review(food, info, row["assessment"], refs, groups)
            pending.append(item)
            evidence.extend(findings)
        FoodAssessment.objects.bulk_create(pending, ignore_conflicts=True)
        AllergenFinding.objects.bulk_create(evidence, batch_size=500, ignore_conflicts=True)
        rows = FoodAssessment.objects.all()
        self.stdout.write(f"assessed={rows.count()} unresolved={rows.filter(reviewed=False).count()} "
                          f"unmatched={Ingredient.objects.count() - rows.count()} "
                          f"findings={dict(Counter(AllergenFinding.objects.values_list('status', flat=True)))}")
