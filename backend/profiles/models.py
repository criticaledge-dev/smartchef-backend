from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.utils import timezone


class Sex(models.TextChoices):
    MALE = "male"
    FEMALE = "female"
    UNSPECIFIED = "unspecified"


class ActivityLevel(models.TextChoices):
    SEDENTARY = "sedentary"
    LIGHT = "light"
    MODERATE = "moderate"
    ACTIVE = "active"
    VERY_ACTIVE = "very_active"


class Goal(models.TextChoices):
    LOSE_WEIGHT = "lose_weight"
    MAINTAIN = "maintain"
    GAIN_WEIGHT = "gain_weight"
    BUILD_MUSCLE = "build_muscle"


def measurement(**kwargs):
    return models.DecimalField(
        max_digits=6, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))],
        **kwargs,
    )


class UserProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    birth_date = models.DateField(validators=[MaxValueValidator(timezone.localdate)])
    height_cm = measurement()
    current_weight_kg = measurement()
    target_weight_kg = measurement(null=True, blank=True)
    sex = models.CharField(max_length=16, choices=Sex)
    activity_level = models.CharField(max_length=16, choices=ActivityLevel)
    goal = models.CharField(max_length=16, choices=Goal)
    meals_per_day = models.IntegerField(
        default=3, validators=[MinValueValidator(2), MaxValueValidator(6)]
    )
    default_servings = models.IntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(20)]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(height_cm__gt=0), name="positive_height"),
            models.CheckConstraint(condition=models.Q(current_weight_kg__gt=0), name="positive_weight"),
            models.CheckConstraint(condition=models.Q(target_weight_kg__gt=0), name="positive_target"),
            models.CheckConstraint(condition=models.Q(meals_per_day__range=(2, 6)), name="valid_meals"),
            models.CheckConstraint(condition=models.Q(default_servings__range=(1, 20)), name="valid_servings"),
            models.CheckConstraint(condition=models.Q(sex__in=Sex.values), name="valid_sex"),
            models.CheckConstraint(condition=models.Q(activity_level__in=ActivityLevel.values), name="valid_activity"),
            models.CheckConstraint(condition=models.Q(goal__in=Goal.values), name="valid_goal"),
        ]

    @property
    def age(self):
        today = timezone.localdate()
        born = self.birth_date
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day))

    @transaction.atomic
    def save(self, **kwargs):
        fields = kwargs.get("update_fields")
        track = fields is None or "current_weight_kg" in fields
        previous = None
        if track and not self._state.adding:
            previous = UserProfile.objects.select_for_update().get(pk=self.pk).current_weight_kg
        super().save(**kwargs)
        if track:
            weight = self._meta.get_field("current_weight_kg").to_python(self.current_weight_kg)
            if previous != weight:
                WeightHistory.objects.create(user_id=self.user_id, weight_kg=weight)


class WeightHistory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    weight_kg = measurement()
    recorded_at = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-recorded_at", "-pk"]
        indexes = [models.Index(fields=["user", "-recorded_at", "-id"])]
        constraints = [
            models.CheckConstraint(condition=models.Q(weight_kg__gt=0), name="positive_history_weight"),
        ]


class CatalogEntry(models.Model):
    code = models.SlugField(primary_key=True)

    class Meta:
        abstract = True
        ordering = ["code"]


class Allergy(CatalogEntry):
    name_tr = models.CharField(max_length=120, blank=True)
    name_en = models.CharField(max_length=120, blank=True)
    is_group = models.BooleanField(default=False)


class Intolerance(CatalogEntry):
    pass


class ReligiousRestriction(CatalogEntry):
    pass


class Cuisine(CatalogEntry):
    pass


class DietType(models.TextChoices):
    OMNIVORE = "omnivore"
    VEGETARIAN = "vegetarian"
    VEGAN = "vegan"
    PESCATARIAN = "pescatarian"
    FLEXITARIAN = "flexitarian"


class DietaryPreferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    diet_type = models.CharField(max_length=16, choices=DietType)
    allergies = models.ManyToManyField(Allergy, blank=True)
    intolerances = models.ManyToManyField(Intolerance, blank=True)
    religious_restrictions = models.ManyToManyField(ReligiousRestriction, blank=True)
    favorite_cuisines = models.ManyToManyField(Cuisine, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(diet_type__in=DietType.values), name="valid_diet_type"),
        ]


class SpecialDiet(models.TextChoices):
    KETOGENIC = "ketogenic"
    MEDITERRANEAN = "mediterranean"
    LOW_CARB = "low_carb"
    HIGH_PROTEIN = "high_protein"
    LOW_FAT = "low_fat"
    PALEO = "paleo"
    GLUTEN_FREE = "gluten_free"
    DAIRY_FREE = "dairy_free"


class DietMode(models.TextChoices):
    STRICT = "strict"
    PREFERRED = "preferred"


class SpecialDietSelection(models.Model):
    preferences = models.ForeignKey(DietaryPreferences, related_name="special_diets", on_delete=models.CASCADE)
    code = models.CharField(max_length=24, choices=SpecialDiet)
    mode = models.CharField(max_length=12, choices=DietMode)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["preferences", "code"], name="one_mode_per_diet"),
            models.CheckConstraint(condition=models.Q(code__in=SpecialDiet.values), name="valid_special_diet"),
            models.CheckConstraint(condition=models.Q(mode__in=DietMode.values), name="valid_diet_mode"),
        ]


class IngredientKind(models.TextChoices):
    EXCLUDED = "excluded"
    DISLIKED = "disliked"
    FAVORITE = "favorite"


class IngredientPreference(models.Model):
    preferences = models.ForeignKey(DietaryPreferences, related_name="ingredient_choices", on_delete=models.CASCADE)
    ingredient = models.ForeignKey("ingredients.Ingredient", on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=IngredientKind)

    class Meta:
        ordering = ["ingredient_id"]
        constraints = [
            models.UniqueConstraint(fields=["preferences", "ingredient"], name="one_kind_per_ingredient"),
            models.CheckConstraint(condition=models.Q(kind__in=IngredientKind.values), name="valid_ingredient_kind"),
        ]


class Equipment(CatalogEntry):
    pass


class CookingSkill(models.TextChoices):
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"


class Currency(models.TextChoices):
    TRY = "TRY"


class KitchenPreferences(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    cooking_skill = models.CharField(max_length=16, choices=CookingSkill)
    max_prep_minutes = models.IntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    max_cooking_minutes = models.IntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    daily_budget = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    currency = models.CharField(max_length=3, choices=Currency, default=Currency.TRY)
    available_equipment = models.ManyToManyField(Equipment, blank=True)
    equipment_known = models.BooleanField(default=False)
    student_mode = models.BooleanField(default=False)
    minimal_cleanup = models.BooleanField(default=False)
    meal_prep_enabled = models.BooleanField(default=False)
    meal_prep_days = models.IntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(7)]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(cooking_skill__in=CookingSkill.values), name="valid_skill"),
            models.CheckConstraint(condition=models.Q(currency__in=Currency.values), name="valid_currency"),
            models.CheckConstraint(condition=models.Q(max_prep_minutes__gt=0), name="positive_prep_time"),
            models.CheckConstraint(condition=models.Q(max_cooking_minutes__gt=0), name="positive_cooking_time"),
            models.CheckConstraint(condition=models.Q(daily_budget__gt=0), name="positive_daily_budget"),
            models.CheckConstraint(condition=models.Q(meal_prep_days__range=(1, 7)), name="valid_prep_days"),
            models.CheckConstraint(
                condition=models.Q(meal_prep_enabled=True) | models.Q(meal_prep_days=1),
                name="disabled_prep_one_day",
            ),
        ]


class MealType(models.TextChoices):
    BREAKFAST = "breakfast"
    MORNING_SNACK = "morning_snack"
    LUNCH = "lunch"
    AFTERNOON_SNACK = "afternoon_snack"
    DINNER = "dinner"
    EVENING_SNACK = "evening_snack"


class MealSchedule(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    meal_type = models.CharField(max_length=20, choices=MealType)
    scheduled_time = models.TimeField()
    position = models.IntegerField(validators=[MinValueValidator(1), MaxValueValidator(6)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.CheckConstraint(condition=models.Q(meal_type__in=MealType.values), name="valid_meal_type"),
            models.CheckConstraint(condition=models.Q(position__range=(1, 6)), name="valid_meal_position"),
            models.UniqueConstraint(fields=["user", "meal_type"], name="unique_user_meal"),
            models.UniqueConstraint(fields=["user", "position"], name="unique_user_position"),
            models.UniqueConstraint(fields=["user", "scheduled_time"], name="unique_user_meal_time"),
        ]
