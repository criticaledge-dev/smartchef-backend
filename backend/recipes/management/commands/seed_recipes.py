from uuid import NAMESPACE_URL, uuid5

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from ingredients.models import Ingredient, IngredientNutrition
from ingredients.usda import SOURCE
from recipes.models import Recipe, RecipeIngredient
from recipes.samples import FOODS, RECIPES
from recipes.serializers import RecipeInput


def resolve_foods():
    usda = dict(IngredientNutrition.objects.filter(
        source_name=SOURCE, source_food_id__in=[str(v) for v in FOODS.values() if isinstance(v, int)],
        ingredient__is_active=True
    ).values_list("source_food_id", "ingredient_id"))
    resolved = {}
    for key, ref in FOODS.items():
        pk = usda.get(str(ref))
        if not pk:
            raise CommandError(f"Missing active ingredient {key} ({ref}). Import 600 USDA foods and --fdc-id 173904.")
        resolved[key] = pk
    return resolved


def payload(sample, foods):
    data = {k: v for k, v in sample.items() if k not in ("key", "ingredients", "steps")}
    data.update(source="SmartChef", license="")
    data["ingredients"] = [
        dict(ingredient_id=foods[food], quantity=amount, unit=unit, position=i, **options)
        for i, (food, amount, unit, options) in enumerate(sample["ingredients"], 1)
    ]
    data["steps"] = [
        dict(instruction_tr=tr, instruction_en=en, position=i, ingredient_positions=positions, **options)
        for i, (tr, en, positions, options) in enumerate(sample["steps"], 1)
    ]
    return data


class Command(BaseCommand):
    help = "Seed SmartChef recipes by FDC ID and repair original system demo oat lines."

    @transaction.atomic
    def handle(self, **options):
        foods = resolve_foods()
        added = 0
        relinked = 0
        for sample in RECIPES:
            pk = uuid5(NAMESPACE_URL, "smartchef:recipe:" + sample["key"])
            if Recipe.objects.filter(pk=pk, is_system=True).exists():
                # Preserve line IDs and their step links. Only repair the two original demo lines.
                if sample["key"] in ("banana-oats", "yogurt-bowl"):
                    position, grams = (1, 100) if sample["key"] == "banana-oats" else (3, 50)
                    relinked += RecipeIngredient.objects.filter(
                        recipe_id=pk, recipe__is_system=True, recipe__creator=None, recipe__source="SmartChef",
                        ingredient__slug="oats", ingredient__nutrition=None, position=position,
                        quantity=grams, unit="g", grams=grams, optional=False,
                    ).update(ingredient_id=foods["oats"])
                continue
            serializer = RecipeInput(data=payload(sample, foods))
            if not serializer.is_valid():
                raise CommandError(f"{sample['key']}: {serializer.errors}")
            serializer.save(id=pk, is_system=True)
            added += 1
        self.stdout.write(f"Created {added} recipes. Skipped {len(RECIPES) - added}.")
        self.stdout.write(f"Relinked {relinked} system oat lines.")
