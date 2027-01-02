import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.contrib.postgres.indexes import GinIndex
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q

from profiles.models import CookingSkill, Cuisine, Equipment, MealType


class Recipe(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name_tr = models.CharField(max_length=180)
    name_en = models.CharField(max_length=180)
    description_tr = models.TextField(blank=True)
    description_en = models.TextField(blank=True)
    prep_minutes = models.PositiveIntegerField()
    cook_minutes = models.PositiveIntegerField()
    difficulty = models.CharField(max_length=16, choices=CookingSkill)
    default_servings = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)])
    cuisine = models.ForeignKey(Cuisine, on_delete=models.PROTECT, null=True, blank=True)
    meal_types = ArrayField(models.CharField(max_length=20, choices=MealType), default=list, blank=True)
    categories = ArrayField(models.SlugField(), default=list, blank=True)
    tags = ArrayField(models.SlugField(), default=list, blank=True)
    equipment = models.ManyToManyField(Equipment, blank=True)
    image_url = models.URLField(blank=True, null=True)
    source = models.CharField(max_length=160, blank=True)
    source_url = models.URLField(blank=True, null=True)
    license = models.CharField(max_length=120, blank=True)
    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, null=True, blank=True)
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name_en", "pk"]
        indexes = [
            GinIndex(fields=["meal_types"], name="recipe_meal_types_gin"),
            GinIndex(fields=["categories"], name="recipe_categories_gin"),
            GinIndex(fields=["tags"], name="recipe_tags_gin"),
            models.Index(fields=["name_en", "id"], condition=Q(is_active=True), name="recipe_active_en"),
            models.Index(fields=["name_tr", "id"], condition=Q(is_active=True), name="recipe_active_tr"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(default_servings__gt=0), name="recipe_positive_servings"),
            models.CheckConstraint(condition=Q(prep_minutes__gt=0) | Q(cook_minutes__gt=0),
                                   name="recipe_has_duration"),
            models.CheckConstraint(condition=Q(difficulty__in=CookingSkill.values), name="recipe_difficulty"),
            models.CheckConstraint(condition=Q(is_system=True, creator=None) |
                                   Q(is_system=False, creator__isnull=False), name="recipe_owner"),
        ]

    @property
    def total_minutes(self):
        return self.prep_minutes + self.cook_minutes


class RecipeIngredient(models.Model):
    class Unit(models.TextChoices):
        GRAMS = "g"
        MG = "mg"
        KG = "kg"
        CL = "cl"
        LITRE = "L"
        DESSERT = "dessert_tsp"
        TEA = "tea_glass"
        WATER = "water_glass"
        SLICE = "slice"
        CLOVE = "clove"
        MILLILITRES = "ml"
        PIECE = "piece"
        LARGE_EGG = "large_egg"
        CUP = "cup"
        TABLESPOON = "tbsp"
        TEASPOON = "tsp"
        PINCH = "pinch"

    recipe = models.ForeignKey(Recipe, related_name="ingredients", on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    quantity = models.DecimalField(max_digits=14, decimal_places=6, validators=[MinValueValidator(Decimal("0.000001"))])
    unit = models.CharField(max_length=12, choices=Unit)
    grams = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True,
                                validators=[MinValueValidator(Decimal("0.000001"))])
    optional = models.BooleanField(default=False)
    note = models.CharField(max_length=255, blank=True)
    group = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["recipe", "position"], name="recipe_line_order"),
            models.CheckConstraint(condition=Q(position__gt=0, quantity__gt=0) &
                                   (Q(grams=None) | Q(grams__gt=0)), name="recipe_line_positive"),
            models.CheckConstraint(condition=~Q(unit="g") | Q(grams=None) | Q(grams=models.F("quantity")),
                                   name="recipe_consistent_grams"),
        ]


class RecipeStep(models.Model):
    recipe = models.ForeignKey(Recipe, related_name="steps", on_delete=models.CASCADE)
    position = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    instruction_tr = models.TextField()
    instruction_en = models.TextField()
    duration_minutes = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    temperature_c = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True,
                                        validators=[MinValueValidator(Decimal("-273.15"))])
    image_url = models.URLField(null=True, blank=True)
    ingredients = models.ManyToManyField(RecipeIngredient, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["recipe", "position"], name="recipe_step_order"),
            models.CheckConstraint(condition=Q(position__gt=0) & (Q(duration_minutes=None) | Q(duration_minutes__gt=0)),
                                   name="recipe_step_positive"),
        ]


class RecipeInteraction(models.Model):
    class Preference(models.TextChoices):
        NORMAL = "normal"
        MORE = "more"
        LESS = "less"
        NEVER = "never"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE)
    favorited_at = models.DateTimeField(null=True)
    rating = models.PositiveSmallIntegerField(null=True)
    recommendation_preference = models.CharField(max_length=10, choices=Preference, default=Preference.NORMAL)
    note = models.CharField(max_length=2000, blank=True)
    note_created_at = models.DateTimeField(null=True)
    note_updated_at = models.DateTimeField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "recipe"], name="personal_recipe_unique"),
            models.CheckConstraint(condition=Q(rating__range=(1, 5)), name="stars_in_range"),
            models.CheckConstraint(condition=Q(recommendation_preference__in=["normal", "more", "less", "never"]),
                                   name="valid_recipe_choice"),
        ]
        indexes = [models.Index(fields=["user", "-favorited_at"]), models.Index(fields=["recipe", "rating"])]


class CookingEvent(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT)
    snapshot = models.JSONField()
    cooked_at = models.DateTimeField()
    servings = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    actual_minutes = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    note = models.CharField(max_length=2000, blank=True)
    meal_type = models.CharField(max_length=20, choices=MealType, null=True, blank=True)
    request_key = models.CharField(max_length=128, null=True)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-cooked_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["user", "request_key"], name="unique_cooking_request"),
            models.CheckConstraint(condition=Q(servings__gt=0) & (Q(actual_minutes=None) | Q(actual_minutes__gt=0)),
                                   name="positive_cooking_values"),
        ]
        indexes = [models.Index(fields=["user", "-cooked_at", "-id"]),
                   models.Index(fields=["user", "recipe", "-cooked_at"])]



class CookingStock(models.Model):
    """Persist the actual operation even if the diary entry is later removed."""
    event_uuid = models.UUIDField(primary_key=True, editable=False)
    event = models.OneToOneField(CookingEvent, related_name="stock_update", null=True, on_delete=models.SET_NULL)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    snapshot = models.JSONField()
    applied_at = models.DateTimeField(auto_now_add=True)
    reversed_at = models.DateTimeField(null=True)
    corrections = models.JSONField(default=list)
    movements = models.ManyToManyField("inventory.StockMovement", related_name="cooking_updates")

    @property
    def status(self):
        return "reversed" if self.reversed_at else "applied"

    def history(self):
        return dict(status=self.status, applied_at=self.applied_at, reversed_at=self.reversed_at,
                    corrections=self.corrections, **self.snapshot)


class CookingReceipt(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)
    result = models.JSONField()
    status_code = models.PositiveSmallIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "key"], name="unique_cooking_stock_key")]
