from decimal import Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .nutrients import NUTRIENTS


class IngredientCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    slug = models.SlugField(unique=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["slug"]


STATES = ("raw", "cooked", "boiled", "baked", "fried", "dried", "frozen", "canned", "roasted", "unspecified")


class Ingredient(models.Model):
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=120, unique=True)
    category = models.ForeignKey(IngredientCategory, on_delete=models.PROTECT, null=True, blank=True)
    description = models.TextField(blank=True)
    preparation_state = models.CharField(max_length=12, choices=[(s, s) for s in STATES], default="unspecified")
    image_url = models.URLField(blank=True, null=True)
    image_source = models.CharField(max_length=255, blank=True, null=True)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(preparation_state__in=STATES), name="ingredient_state_valid")
        ]


def nutrient():
    return models.DecimalField(max_digits=14, decimal_places=6, blank=True, null=True,
                               validators=[MinValueValidator(0), MaxValueValidator(Decimal("99999999.999999"))])


class IngredientNutrition(models.Model):
    """One source record per ingredient, all amounts per 100 g."""

    ingredient = models.OneToOneField(Ingredient, related_name="nutrition", on_delete=models.CASCADE)
    source_name = models.CharField(max_length=100)
    source_food_id = models.CharField(max_length=64)
    source_url = models.URLField()
    dataset_type = models.CharField(max_length=64)
    dataset_version = models.CharField(max_length=64)
    imported_at = models.DateTimeField(default=timezone.now)
    source_description = models.TextField()
    license = models.CharField(max_length=100)
    energy_kcal = nutrient()
    protein_g = nutrient()
    carbohydrate_g = nutrient()
    fat_g = nutrient()
    dietary_fiber_g = nutrient()
    total_sugars_g = nutrient()
    added_sugars_g = nutrient()
    saturated_fat_g = nutrient()
    sodium_mg = nutrient()
    potassium_mg = nutrient()
    calcium_mg = nutrient()
    iron_mg = nutrient()
    magnesium_mg = nutrient()
    phosphorus_mg = nutrient()
    zinc_mg = nutrient()
    vitamin_a_ug = nutrient()
    vitamin_c_mg = nutrient()
    vitamin_d_ug = nutrient()
    vitamin_e_mg = nutrient()
    vitamin_b6_mg = nutrient()
    vitamin_b12_ug = nutrient()
    folate_ug = nutrient()
    cholesterol_mg = nutrient()
    water_g = nutrient()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["source_name", "source_food_id"], name="unique_food_source"),
            models.CheckConstraint(
                condition=models.Q(**{f"{key}__range": (0, Decimal("99999999.999999")) for key in NUTRIENTS}),
                name="valid_ingredient_amounts",
            ),
        ]
