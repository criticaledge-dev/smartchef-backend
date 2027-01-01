"""Recipe input composition, independent of intake tracking and HTTP."""
from decimal import Decimal, localcontext

from rest_framework.exceptions import NotFound, ValidationError

from ingredients.nutrients import NUTRIENTS, calculate_ingredient_nutrition
from ingredients.usda import DATASET, SOURCE
from nutrition.plan_views import plan_for
from nutrition.services.nutrients import nutrient_targets
from nutrition.services.target_constants import AMDR, KCAL_PER_GRAM

from .scaling import CALCULATION_PRECISION, SYSTEMS, convert, number

CORE = ("energy_kcal", "protein_g", "carbohydrate_g", "fat_g")
MACROS = {field: field.removesuffix("_g") + "_grams" for field in CORE[1:]}


def unit(key):
    suffix = key.rsplit("_", 1)[-1]
    return "µg" if suffix == "ug" else suffix


def selected_lines(recipe, include_optional, optional_positions):
    lines = list(recipe.ingredients.all())
    selected = set(optional_positions)
    if selected - {line.position for line in lines if line.optional} or (include_optional and selected):
        raise ValueError("Choose optional positions from this recipe or include all.")
    included = [line for line in lines if not line.optional or include_optional or line.position in selected]
    if not included:
        raise ValueError("Select at least one ingredient.")
    return included


def recipe_nutrition(recipe, servings, *, include_optional=False, optional_positions=(), unit_system="us", lang="en"):
    if type(servings) is not int or not 1 <= servings <= 20 or unit_system not in SYSTEMS:
        raise ValueError("Invalid servings or measurement system.")
    included = selected_lines(recipe, include_optional, optional_positions)
    with localcontext() as ctx:
        ctx.prec = CALCULATION_PRECISION
        return calculate(recipe, included, servings, unit_system, lang)


def calculate(recipe, lines, servings, system, lang):
    base = recipe.default_servings
    rows, warnings, missing_mass = [], [], []
    weights = Decimal(0)
    sums = dict.fromkeys(NUTRIENTS, Decimal(0))
    gaps = {key: [] for key in NUTRIENTS}
    references = set()
    for line in lines:
        food = line.ingredient
        names = {t.language_code: t.display_name for t in food.translations.all()}
        record = getattr(food, "nutrition", None)
        grams, source = convert(line, system)
        if grams is None:
            warnings.append({"position": line.position, "reason": source})
            missing_mass.append(line.position)
        else:
            weights += grams
            if source.get("approximate"):
                warnings.append({"position": line.position, "reason": "approximate_mass"})
            for attr in ("reference", "volume_reference"):
                if attr in source:
                    references.add(source[attr])
        if record is None:
            warnings.append({"position": line.position, "reason": "missing_nutrition_record"})
        elif record.source_name == SOURCE:
            references.add("usda-fdc")
            if record.dataset_type == DATASET:
                references.add("usda-sr-legacy")
        values = calculate_ingredient_nutrition(food, grams) if grams is not None else dict.fromkeys(NUTRIENTS)
        for key, value in values.items():
            if value is None:
                gaps[key].append(line.position)
            else:
                sums[key] += value
        rows.append(dict(
            position=line.position, ingredient_id=food.pk, preparation_state=food.preparation_state,
            name=names.get(lang) or names.get("en") or food.name, optional=line.optional,
            scaled_grams=number(grams * servings / base) if grams is not None else None,
            conversion_source=source if grams is not None else None,
            source=None if not record else dict(name=record.source_name, url=record.source_url,
                license=record.license, source_food_id=record.source_food_id,
                fdc_id=record.source_food_id if record.source_name == SOURCE else None,
                description=record.source_description, dataset=record.dataset_type, version=record.dataset_version),
            nutrients={k: number(v * servings / base) if v is not None else None for k, v in values.items()},
        ))

    coverage, complete, known = {}, {}, {}
    for key, absent in gaps.items():
        count = len(lines) - len(absent)
        status = "complete" if not absent else "partial" if count else "unavailable"
        coverage[key] = dict(status=status, known_lines=count, total_lines=len(lines), unit=unit(key))
        complete[key] = sums[key] if not absent else None
        known[key] = number(sums[key] * servings / base) if count else None

    def amounts(multiplier, divisor):
        return {k: number(v * multiplier / divisor) if v is not None and divisor else None
                for k, v in complete.items()}

    if any(gaps.values()):
        warnings.append({"reason": "incomplete_nutrient_data"})
    return dict(
        recipe_id=str(recipe.pk), servings=servings, original_servings=base, unit_system=system,
        total_nutrition=amounts(servings, base), per_serving_nutrition=amounts(1, base),
        per_100g_nutrition=amounts(100, None if missing_mass else weights),
        total_grams=None if missing_mass else number(weights * servings / base),
        grams_per_serving=None if missing_mass else number(weights / base),
        per_100g_basis="ingredient_mixture_before_cooking", known_subtotals=known,
        included_optional_positions=[line.position for line in lines if line.optional],
        ingredient_breakdown=rows, data_completeness=coverage,
        missing_data={k: v for k, v in gaps.items() if v}, missing_grams=missing_mass,
        calculation_method="USDA per 100 g x input grams / 100, no cooking adjustments",
        warnings=warnings, references=sorted(references),
        daily_target_comparison=None, meal_target_comparison=None,
    )


def compare(values, targets):
    result = {}
    for key, ref in targets.items():
        amount = values.get(key)
        limit = ref["value"]
        percent = None
        if amount is not None and limit is not None and limit > 0:
            percent = number(Decimal(amount) * 100 / limit)
        result[key] = dict(target=number(limit) if limit is not None else None, percentage=percent,
                           comparison=ref["comparison"], unit=ref["unit"])
    return result


def plan_targets(calories, macros):
    targets = {"energy_kcal": dict(value=calories, comparison="target", unit="kcal")}
    for key, field in MACROS.items():
        targets[key] = dict(value=macros[field], comparison="target", unit="g")
    return targets


def personalize(result, user, day, meal_type):
    result.update(date=day, meal_type=meal_type, day_type=None)
    try:
        plan = plan_for(user, day)["days"][day.weekday()]
    except (NotFound, ValidationError) as error:
        result["warnings"].append({"reason": "targets_unavailable", "detail": error.detail})
        return
    result["day_type"] = plan["day_type"]
    result["warnings"].extend(plan["warnings"])
    calories = plan["adjusted_calories"]
    targets = plan_targets(calories, plan["macro_targets"])
    additional = nutrient_targets(calories)
    targets.update(additional)
    refs = {v["reference_slug"] for v in additional.values()}
    for group in plan["reference_slugs"].values():
        refs.update([group] if isinstance(group, str) else group)
    result["references"] = sorted(set(result["references"]) | refs)
    values = result["per_serving_nutrition"]
    result["daily_target_comparison"] = compare(values, targets)
    # AMDR is a daily energy share interval, separate from a user's point target.
    for field, (low, high), factor in zip(MACROS, AMDR, KCAL_PER_GRAM, strict=True):
        amount = values[field]
        result["daily_target_comparison"][field]["daily_energy_range"] = dict(
            comparison="range", unit="%", lower=low, upper=high,
            serving_percentage=number(Decimal(amount) * factor * 100 / calories)
            if amount is not None and calories > 0 else None,
        )
    if meal_type:
        meal = next((row for row in plan["meals"] if row["meal_type"] == meal_type), None)
        if meal:
            result["meal_target_comparison"] = compare(values, plan_targets(meal["target_calories"], meal))
        else:
            result["warnings"].append({"reason": "meal_not_scheduled"})
