import uuid
from decimal import Decimal

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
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
        MILLILITRES = "ml"
        PIECE = "piece"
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
