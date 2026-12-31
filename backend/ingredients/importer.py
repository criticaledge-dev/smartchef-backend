from collections import Counter
from itertools import batched, islice

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from .models import Ingredient, IngredientCategory, IngredientNutrition
from .usda import DATASET, SOURCE, VERSION, map_values, ranked, read_catalog


def source_fields(key, name, data):
    return dict(source_description=name, dataset_type=DATASET, dataset_version=VERSION,
                source_url=f"https://fdc.nal.usda.gov/food-details/{key}/nutrients",
                license="CC0-1.0", **map_values(data))


def apply_batch(keys, foods, values, categories, dry_run):
    existing = {record.source_food_id: record for record in
                IngredientNutrition.objects.filter(source_name=SOURCE, source_food_id__in=keys)}
    counts = Counter()
    new_foods, pending = [], []
    for key in keys:
        name, category, state = foods[key]
        fields = source_fields(key, name, values[key])
        if key in existing:
            record = existing[key]
            if all(getattr(record, k) == v for k, v in fields.items()):
                counts["unchanged"] += 1
                continue
            if not dry_run:
                for field, value in fields.items():
                    setattr(record, field, value)
                record.imported_at = timezone.now()
                record.save()
            counts["updated"] += 1
            continue

        # Only one unqualified demo food has a reviewed generic equivalent.
        food = None
        if key == "171413" and name.lower() == "oil, olive, salad or cooking":
            food = Ingredient.objects.filter(slug="olive-oil", name="Olive oil",
                                             preparation_state="unspecified", nutrition=None).first()
        if food is None:
            food = Ingredient(name=name, slug=f"usda-{key}-{slugify(name)[:90].rstrip('-')}",
                              preparation_state=state, category=categories[category])
            new_foods.append(food)
        else:
            counts["linked"] += 1
        pending.append((food, key, fields))
        counts["created"] += 1
    if not dry_run:
        Ingredient.objects.bulk_create(new_foods)
        IngredientNutrition.objects.bulk_create([
            IngredientNutrition(ingredient=food, source_name=SOURCE, source_food_id=key, **fields)
            for food, key, fields in pending
        ])
    return counts


def import_usda(path, *, limit=None, batch_size=250, dry_run=False, fdc_id=None):
    if batch_size < 1 or (limit is not None and limit < 1):
        raise ValueError("Limit and batch size must be positive.")
    foods, values = read_catalog(path)
    if fdc_id is not None:
        if fdc_id not in values:
            raise ValueError("Requested FDC ID has no usable SR Legacy record.")
        if fdc_id == "173904" and foods[fdc_id][0] != "Cereals, oats, regular and quick, not fortified, dry":
            raise ValueError("Unexpected SR Legacy description for FDC 173904.")
    counts = Counter(skipped=len(foods) - len(values))
    # Parse before locking. Roll back all batches if any write fails.
    with transaction.atomic():
        rows = IngredientCategory.objects.all()
        if not dry_run:
            rows = rows.select_for_update()
        categories = {c.slug: c for c in rows}
        selected = [fdc_id] if fdc_id is not None else list(islice(ranked(foods, values), limit))
        missing = {foods[key][1] for key in selected} - categories.keys()
        if missing:
            raise ValueError(f"Missing categories: {sorted(missing)}. Run migrate first.")
        for keys in batched(selected, batch_size):
            counts.update(apply_batch(keys, foods, values, categories, dry_run))
    return counts
