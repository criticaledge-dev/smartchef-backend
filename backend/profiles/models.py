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
