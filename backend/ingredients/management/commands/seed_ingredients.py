from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from ingredients.models import Ingredient, IngredientCategory


DEMO = (
    "Apple", "Banana", "Broccoli", "Brown rice", "Carrot", "Chicken breast",
    "Chickpeas", "Egg", "Garlic", "Milk", "Oats", "Olive oil", "Onion",
    "Peanut", "Red lentils", "Salmon", "Spinach", "Tofu", "Tomato", "White rice",
)


DEMO_CATEGORIES = {
    "vegetables": "broccoli carrot garlic onion spinach tomato".split(),
    "fruits": "apple banana".split(),
    "grains": "brown-rice oats white-rice".split(),
    "legumes": "chickpeas red-lentils tofu".split(),
    "poultry": "chicken-breast".split(),
    "seafood": "salmon".split(),
    "dairy": "milk".split(),
    "eggs": "egg".split(),
    "nuts_and_seeds": "peanut".split(),
    "oils_and_fats": "olive-oil".split(),
}


class Command(BaseCommand):
    help = "Add missing demo ingredients without changing existing entries."

    @transaction.atomic
    def handle(self, **options):
        count = 0
        categories = {slug: pk for category, pk in IngredientCategory.objects.values_list("slug", "pk")
                      for slug in DEMO_CATEGORIES.get(category, [])}
        for name in DEMO:
            slug = slugify(name)
            _, created = Ingredient.objects.get_or_create(
                slug=slug, defaults={"name": name, "category_id": categories.get(slug)}
            )
            count += created
        self.stdout.write(f"Added {count} ingredients.")
