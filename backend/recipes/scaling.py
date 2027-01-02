"""Read-only serving calculations. The original line is always the baseline."""
import csv
from decimal import Decimal, ROUND_HALF_UP, localcontext
from functools import lru_cache
from pathlib import Path

from ingredients.localization import state_label
from ingredients.usda import DATASET, SOURCE, VERSION

D = Decimal
CALCULATION_PRECISION = 60
US_FL_OZ_ML = D("29.5735")
MASS = {"mg": D("0.001"), "g": D(1), "kg": D(1000)}
VOLUME = {"ml": 1, "cl": 10, "L": 1000, "tea_glass": 100, "water_glass": 200,
          "dessert_tsp": 5, "cup": 240, "tbsp": 15, "tsp": 5}
SYSTEMS = {
    "us": VOLUME,
    "tr": {**VOLUME, "tsp": D("2.5"), "tbsp": 10},
    "metric": {**VOLUME, "cup": 250},
}
LABELS = {
    "large_egg": ("büyük boy yumurta (kabuksuz)", "large egg (without shell)"),
    "piece": ("adet", "piece"), "slice": ("dilim", "slice"), "clove": ("diş", "clove"),
    "pinch": ("tutam", "pinch"), "cup": ("cup", "cup"), "tsp": ("çay kaşığı", "teaspoon"),
    "tbsp": ("yemek kaşığı", "tablespoon"), "dessert_tsp": ("tatlı kaşığı", "dessert spoon"),
    "tea_glass": ("çay bardağı", "tea glass"), "water_glass": ("su bardağı", "water glass"),
}
FRACTIONS = {D(".25"): "¼", D(".5"): "½", D(".75"): "¾"}


def number(value):
    raw = format(value, "f")
    return raw.rstrip("0").rstrip(".") if "." in raw else raw


@lru_cache(maxsize=1)
def portions():
    with Path(__file__).with_name("usda_portions.csv").open(encoding="utf-8") as stream:
        return {(r["food_id"], r["unit"]): r for r in csv.DictReader(stream)}


def convert(line, system):
    unit, qty = line.unit, line.quantity
    if line.grams is not None:
        return line.grams, {"type": "recipe_line", "position": line.position}
    if unit in MASS:
        return qty * MASS[unit], {"type": "metric", "reference": "nist-kitchen"}
    record = getattr(line.ingredient, "nutrition", None)
    if not record or (record.source_name, record.dataset_type, record.dataset_version) != (SOURCE, DATASET, VERSION):
        return None, "no_matching_source"
    key = record.source_food_id
    data = portions()
    row = data.get((key, unit))
    if unit in VOLUME and unit != "ml" and VOLUME[unit] != SYSTEMS[system][unit]:
        row = None
    if row is None and unit in VOLUME:
        row = data.get((key, "ml"))
        qty *= SYSTEMS[system][unit]
    if row is None and unit in ("ml", "cl", "L"):
        row = data.get((key, "us_fl_oz"))
        if row:
            # Multiply before division so the density is never rounded independently.
            qty = line.quantity * VOLUME[unit]
    if row is None:
        return None, "missing_density" if unit in VOLUME else "missing_portion"
    mass = qty * D(row["grams"])
    metadata = {
        "type": "density" if row["unit"] in ("ml", "us_fl_oz") else "portion",
        "reference": "usda-fdc", "source": record.source_name, "url": record.source_url,
        "food_id": key, "portion_id": row["portion_id"], "modifier": row["modifier"],
        "version": VERSION, "standard": "usda", "status": "source_checked",
        "reference_grams": row["grams"],
    }
    if row["unit"] == "us_fl_oz":
        metadata.update(volume_reference="nist-us-fl-oz", reference_ml=str(US_FL_OZ_ML), approximate=True)
        return mass / US_FL_OZ_ML, metadata
    return mass, metadata


def display(value, unit, lang):
    if unit in MASS:
        value *= MASS[unit]
        unit = "g"
        if value >= 1000:
            value, unit = value / 1000, "kg"
        elif value < 1:
            value, unit = value * 1000, "mg"
    elif unit in ("ml", "cl", "L"):
        value *= VOLUME[unit]
        unit = "ml"
        if value >= 1000:
            value, unit = value / 1000, "L"
    fraction = FRACTIONS.get(value % 1) if unit in ("piece", "large_egg", "clove", "slice") else None
    if fraction:
        label = (str(int(value)) if value >= 1 else "") + fraction
    else:
        rounded = value.quantize(D(".001"), rounding=ROUND_HALF_UP)
        label = number(rounded or value)
    if lang == "tr":
        label = label.replace(".", ",")
    return label, LABELS[unit][lang == "en"] if unit in LABELS else unit


def serving_target(recipe, servings, profile_servings):
    base = recipe.default_servings
    source, target = "recipe", base
    if servings is not None:
        source, target = "request", servings
    elif profile_servings is not None:
        source, target = "profile", profile_servings
    if type(target) is not int or not 1 <= target <= 20 or base <= 0:
        raise ValueError("Servings must be an integer from 1 to 20.")
    return source, target


def scale_recipe(recipe, servings=None, *, profile_servings=None, unit_system="us", lang="en"):
    if unit_system not in SYSTEMS or lang not in ("tr", "en"):
        raise ValueError("Unknown unit system or language.")
    base = recipe.default_servings
    source, target = serving_target(recipe, servings, profile_servings)
    items, missing, warnings = [], [], []
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        total = D(0)
        for line in recipe.ingredients.all():
            food = line.ingredient
            names = {t.language_code: t.display_name for t in food.translations.all()}
            scaled = line.quantity * target / base
            shown, unit = display(scaled, line.unit, lang)
            grams, evidence = convert(line, unit_system)
            if grams is None:
                missing.append(line.position)
                warnings.append({"position": line.position, "reason": evidence})
            else:
                total += grams
            items.append(dict(
                ingredient_id=food.pk, name=names.get(lang) or names.get("en") or food.name,
                preparation_state=food.preparation_state, localized_preparation_state=state_label(food.preparation_state, lang),
                position=line.position, group=line.group, optional=line.optional, note=line.note,
                original_quantity=number(line.quantity), original_unit=line.unit, scaled_quantity=number(scaled),
                display_quantity=shown, display_unit=unit,
                volume_ml=number(line.quantity * SYSTEMS[unit_system][line.unit] * target / base)
                if line.unit in VOLUME else None,
                scaled_grams=number(grams * target / base) if grams is not None else None,
                conversion_source=evidence if grams is not None else None,
                conversion_status="converted" if grams is not None else "unavailable",
            ))
        return dict(recipe_id=str(recipe.pk), original_servings=base, target_servings=target,
                    servings_source=source, scale_factor=number(D(target) / base), language=lang,
                    unit_system=unit_system, ingredients=items, warnings=warnings,
                    reference_slugs=["nist-kitchen", "tr-kitchen", "tr-spoon", "usda-fdc", "nist-us-fl-oz",
                                     "fdc-egg-large", "fdc-whole-milk"],
                    total_grams=None if missing or not items else number(total * target / base),
                    grams_per_serving=None if missing or not items else number(total / base),
                    missing_grams=missing, conversion_complete=not missing and bool(items),
                    prep_minutes=recipe.prep_minutes, cook_minutes=recipe.cook_minutes,
                    total_minutes=recipe.total_minutes,
                    steps=list(recipe.steps.values("position", "duration_minutes", "temperature_c")))
