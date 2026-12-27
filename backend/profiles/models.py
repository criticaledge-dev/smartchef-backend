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
        constraints = [
            models.CheckConstraint(condition=models.Q(weight_kg__gt=0), name="positive_history_weight"),
        ]


class CatalogEntry(models.Model):
    code = models.SlugField(primary_key=True)

    class Meta:
        abstract = True
        ordering = ["code"]


class Allergy(CatalogEntry):
    pass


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
