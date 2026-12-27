import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from profiles.models import Goal, MealType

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


class MealShare(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    meal_type = models.CharField(max_length=20, choices=MealType)
    percentage = models.DecimalField(max_digits=5, decimal_places=2)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "meal_type"], name="unique_user_meal_share"),
            models.CheckConstraint(condition=models.Q(meal_type__in=MealType.values), name="valid_share_meal"),
            models.CheckConstraint(
                condition=models.Q(percentage__gt=0, percentage__lte=100), name="valid_meal_percentage",
            ),
        ]


class TrainingSchedule(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    calorie_cycling_enabled = models.BooleanField(default=False)
    training_day_extra_kcal = optional_decimal(Decimal("0.01"), MAX_CALORIES)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(training_day_extra_kcal__gt=0, training_day_extra_kcal__lte=MAX_CALORIES),
                name="valid_training_extra",
            ),
            models.CheckConstraint(
                condition=models.Q(calorie_cycling_enabled=False) | models.Q(training_day_extra_kcal__isnull=False),
                name="cycling_requires_extra",
            ),
        ]


class TrainingDay(models.Model):
    schedule = models.ForeignKey(TrainingSchedule, related_name="training_days", on_delete=models.CASCADE)
    weekday = models.PositiveSmallIntegerField()

    class Meta:
        ordering = ["weekday"]
        constraints = [
            models.UniqueConstraint(fields=["schedule", "weekday"], name="unique_training_weekday"),
            models.CheckConstraint(condition=models.Q(weekday__range=(1, 7)), name="iso_training_weekday"),
        ]


class CalculationSnapshot(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    calculated_at = models.DateTimeField(default=timezone.now)
    effective_date = models.DateField(default=timezone.localdate)
    trigger = models.CharField(max_length=32)
    profile_snapshot = models.JSONField()
    settings_snapshot = models.JSONField()
    energy_result = models.JSONField()
    calorie_target_result = models.JSONField(null=True)
    macro_result = models.JSONField(null=True)
    formula_versions = models.JSONField()
    reference_slugs = models.JSONField()
    warnings = models.JSONField()
    schema_version = models.PositiveSmallIntegerField(default=1)
    input_fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-calculated_at", "-id"]
        indexes = [
            models.Index(fields=["user", "-calculated_at", "-id"]),
            models.Index(fields=["user", "effective_date", "-calculated_at"]),
        ]


class GoalPeriod(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active"
        COMPLETED = "completed"
        REPLACED = "replaced"
        CANCELLED = "cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    goal_type = models.CharField(max_length=16, choices=Goal)
    starting_weight_kg = models.DecimalField(max_digits=6, decimal_places=2)
    target_weight_kg = models.DecimalField(max_digits=6, decimal_places=2, null=True)
    started_at = models.DateTimeField(default=timezone.now)
    ended_at = models.DateTimeField(null=True)
    status = models.CharField(max_length=12, choices=Status, default=Status.ACTIVE)

    class Meta:
        ordering = ["-started_at", "-id"]
        indexes = [models.Index(fields=["user", "-started_at"])]
        constraints = [
            models.UniqueConstraint(fields=["user"], condition=models.Q(status="active"), name="one_active_goal"),
            models.CheckConstraint(
                condition=models.Q(status="active", ended_at__isnull=True)
                | models.Q(status__in=["completed", "replaced", "cancelled"], ended_at__gte=models.F("started_at"),
                           ended_at__isnull=False),
                name="valid_goal_period",
            ),
        ]


MAX_WATER_ENTRY_ML = 3000


class HydrationSettings(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    tracking_enabled = models.BooleanField(default=True)
    daily_water_goal_ml = models.PositiveIntegerField(null=True, blank=True, validators=[MinValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=models.Q(daily_water_goal_ml__gt=0), name="positive_water_goal"),
        ]


class WaterGoalVersion(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    effective_date = models.DateField()
    daily_water_goal_ml = models.PositiveIntegerField(null=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "effective_date"], name="one_water_goal_per_day"),
            models.CheckConstraint(condition=models.Q(daily_water_goal_ml__gt=0), name="positive_versioned_goal"),
        ]


class WaterIntake(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    amount_ml = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(MAX_WATER_ENTRY_ML)])
    consumed_at = models.DateTimeField(default=timezone.now)
    client_request_id = models.CharField(max_length=128, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-consumed_at", "-id"]
        indexes = [models.Index(fields=["user", "-consumed_at", "-id"])]
        constraints = [
            models.UniqueConstraint(fields=["user", "client_request_id"], name="unique_water_request"),
            models.CheckConstraint(condition=models.Q(amount_ml__range=(1, MAX_WATER_ENTRY_ML)),
                                   name="valid_water_intake"),
        ]
