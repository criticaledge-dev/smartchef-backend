from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .services.constants import DEFAULT_METHOD, METHODS
from .services.target_constants import CALORIE_MODES, MACRO_MODES, MAX_CALORIES, MIN_CALORIES, PRESETS


class ScientificReference(models.Model):
    slug = models.SlugField(unique=True)
    title = models.CharField(max_length=300)
    authors = models.TextField()
    publication_year = models.PositiveSmallIntegerField(blank=True, null=True)
    publisher = models.CharField(max_length=200)
    doi = models.CharField(max_length=200, blank=True)
    url = models.URLField(max_length=500)
    description = models.TextField()
    limitations = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["slug"]


def optional_decimal(low, high):
    return models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(low), MaxValueValidator(high)],
    )


class NutritionSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    preferred_energy_method = models.CharField(max_length=24, choices=METHODS, default=DEFAULT_METHOD)
    calorie_mode = models.CharField(max_length=16, choices=[(m, m) for m in CALORIE_MODES], default="automatic")
    manual_calories = optional_decimal(MIN_CALORIES, MAX_CALORIES)
    macro_mode = models.CharField(max_length=24, choices=[(m, m) for m in MACRO_MODES], default="automatic")
    macro_preset = models.CharField(max_length=24, choices=[(p, p) for p in PRESETS], null=True, blank=True)
    protein_percentage = optional_decimal(0, 100)
    carbohydrate_percentage = optional_decimal(0, 100)
    fat_percentage = optional_decimal(0, 100)
    protein_grams = optional_decimal(Decimal("0.01"), 1500)
    carbohydrate_grams = optional_decimal(Decimal("0.01"), 1500)
    fat_grams = optional_decimal(Decimal("0.01"), 1500)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(preferred_energy_method__in=list(METHODS)),
                name="valid_energy_method",
            )
        ]
