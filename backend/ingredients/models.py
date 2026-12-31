from decimal import Decimal

from django.contrib.postgres.indexes import GinIndex
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from .localization import normalize
from .nutrients import NUTRIENTS


class FoodAssessment(models.Model):
    """Evidence about a named food, independent of per-100 g measurements."""
    ingredient = models.OneToOneField("Ingredient", related_name="assessment", on_delete=models.CASCADE)
    origin = models.CharField(max_length=16, choices=[(x, x) for x in (
        "plant", "other", "egg", "milk", "honey", "meat", "fish", "shellfish", "animal", "unknown"
    )], default="unknown")
    compound = models.BooleanField(default=True)
    flags = models.JSONField(default=dict)
    source = models.ForeignKey("nutrition.ScientificReference", on_delete=models.PROTECT)
    source_url = models.URLField(max_length=500)
    evidence = models.TextField()
    reviewed = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)


class AllergenFinding(models.Model):
    class Status(models.TextChoices):
        CONTAINS = "contains"
        MAY = "may_contain"
        UNDETECTED = "not_detected_in_known_ingredients"
        UNKNOWN = "unknown"

    ingredient = models.ForeignKey("Ingredient", related_name="allergen_findings", on_delete=models.CASCADE)
    allergy = models.ForeignKey("profiles.Allergy", on_delete=models.PROTECT)
    status = models.CharField(max_length=40, choices=Status, default=Status.UNKNOWN)
    source = models.ForeignKey("nutrition.ScientificReference", on_delete=models.PROTECT)
    source_url = models.URLField(max_length=500)
    explanation = models.TextField()
    reviewed = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ingredient", "allergy"], name="one_food_allergen"),
            models.CheckConstraint(condition=models.Q(status__in=[
                "contains", "may_contain", "not_detected_in_known_ingredients", "unknown"
            ]), name="valid_allergen_status"),
        ]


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


LANGUAGES = ("tr", "en")
SOURCES = ("manual", "curated", "generated", "imported")
STATUSES = ("pending", "reviewed", "verified")


class IngredientTranslation(models.Model):
    ingredient = models.ForeignKey(Ingredient, related_name="translations", on_delete=models.CASCADE)
    language_code = models.CharField(max_length=8, choices=[(s, s) for s in LANGUAGES])
    display_name = models.CharField(max_length=255)
    normalized_name = models.TextField(editable=False)
    description = models.TextField(blank=True)
    translation_source = models.CharField(max_length=12, choices=[(s, s) for s in SOURCES], default="manual")
    verification_status = models.CharField(max_length=10, choices=[(s, s) for s in STATUSES], default="pending")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, **kwargs):
        self.normalized_name = normalize(self.display_name)
        if kwargs.get("update_fields") and "display_name" in kwargs["update_fields"]:
            kwargs["update_fields"] = {*kwargs["update_fields"], "normalized_name"}
        super().save(**kwargs)

    class Meta:
        ordering = ["language_code"]
        constraints = [
            models.UniqueConstraint(fields=["ingredient", "language_code"], name="unique_food_language"),
            models.CheckConstraint(condition=models.Q(language_code__in=LANGUAGES, translation_source__in=SOURCES,
                                                      verification_status__in=STATUSES) & ~models.Q(normalized_name=""),
                                   name="valid_translation"),
        ]
        indexes = [GinIndex(fields=["normalized_name"], opclasses=["gin_trgm_ops"], name="translation_trgm")]


class IngredientAlias(models.Model):
    ingredient = models.ForeignKey(Ingredient, related_name="aliases", on_delete=models.CASCADE)
    language_code = models.CharField(max_length=8, choices=[(s, s) for s in LANGUAGES])
    alias = models.CharField(max_length=255)
    normalized_alias = models.TextField(editable=False)
    source = models.CharField(max_length=12, choices=[(s, s) for s in SOURCES], default="manual")
    is_active = models.BooleanField(default=True)

    def save(self, **kwargs):
        self.normalized_alias = normalize(self.alias)
        if kwargs.get("update_fields") and "alias" in kwargs["update_fields"]:
            kwargs["update_fields"] = {*kwargs["update_fields"], "normalized_alias"}
        super().save(**kwargs)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ingredient", "language_code", "normalized_alias"],
                                    name="unique_food_alias"),
            models.CheckConstraint(condition=models.Q(language_code__in=LANGUAGES, source__in=SOURCES)
                                   & ~models.Q(normalized_alias=""), name="valid_food_alias"),
        ]
        indexes = [GinIndex(fields=["normalized_alias"], opclasses=["gin_trgm_ops"], name="alias_trgm")]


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
