from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from ingredients.models import Ingredient


DEMO = (
    "Apple", "Banana", "Broccoli", "Brown rice", "Carrot", "Chicken breast",
    "Chickpeas", "Egg", "Garlic", "Milk", "Oats", "Olive oil", "Onion",
    "Peanut", "Red lentils", "Salmon", "Spinach", "Tofu", "Tomato", "White rice",
)


class Command(BaseCommand):
    help = "Add missing demo ingredients without changing existing entries."

    @transaction.atomic
    def handle(self, **options):
        count = 0
        for name in DEMO:
            _, created = Ingredient.objects.get_or_create(slug=slugify(name), defaults={"name": name})
            count += created
        self.stdout.write(f"Added {count} ingredients.")
