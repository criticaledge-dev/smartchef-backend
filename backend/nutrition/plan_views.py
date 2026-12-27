import re
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from profiles.dietary import split_preferences
from profiles.models import DietaryPreferences, MealSchedule, UserProfile

from .models import MealShare, TrainingDay, TrainingSchedule
from .plan_serializers import DistributionInput, TrainingInput
from .services.distribution import WEIGHTS, meal_layout
from .services.planning import ASSUMPTIONS, VERSION, build_week
from .services.targets import calculate_target
from .views import PublicReadOnly, settings_for, target_for, training_for, validate_cycling


def profile_for(user, lock=False):
    profiles = UserProfile.objects.select_for_update() if lock else UserProfile.objects
    try:
        return profiles.get(user=user)
    except UserProfile.DoesNotExist:
        raise NotFound("Create a profile at /api/v1/profile/ first.") from None


def layout_for(profile, replacement=None):
    rows = list(MealSchedule.objects.filter(user_id=profile.user_id).values(
        "meal_type", "position", "scheduled_time"
    ))
    if replacement is None:
        shares = MealShare.objects.filter(user_id=profile.user_id).values_list("meal_type", "percentage")
        replacement = dict(shares)
    try:
        return meal_layout(profile.meals_per_day, rows, replacement or None)
    except ValueError as error:
        raise ValidationError({"detail": str(error)}) from None


class DistributionView(APIView):
    def get(self, request):
        layout, _ = layout_for(profile_for(request.user))
        return Response(layout)

    @transaction.atomic
    def put(self, request):
        serializer = DistributionInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        profile = profile_for(request.user, lock=True)
        shares = {row["meal_type"]: row["percentage"] for row in serializer.validated_data.get("meals", [])}
        layout, _ = layout_for(profile, shares)
        MealShare.objects.filter(user=request.user).delete()
        if shares:
            MealShare.objects.bulk_create([
                MealShare(user=request.user, meal_type=name, percentage=value)
                for name, value in shares.items()
            ])
        return Response(layout)


class TrainingView(APIView):
    def get(self, request):
        return Response(training_for(request.user))

    @transaction.atomic
    def put(self, request):
        serializer = TrainingInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        if data["calorie_cycling_enabled"]:
            settings = settings_for(request.user)
            validate_cycling(target_for(request.user, settings), settings, data)
        days = data["training_days"]
        schedule, _ = TrainingSchedule.objects.update_or_create(
            user=request.user, defaults={k: v for k, v in data.items() if k != "training_days"}
        )
        schedule.training_days.all().delete()
        TrainingDay.objects.bulk_create([TrainingDay(schedule=schedule, weekday=day) for day in days])
        return Response(data)


def requested_date(params):
    if "date" not in params:
        return timezone.localdate()
    raw = params["date"]
    if len(params.getlist("date")) != 1 or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        raise ValidationError({"date": "Use one YYYY-MM-DD date."})
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError({"date": "Invalid calendar date."}) from None


def plan_for(user, selected):
    monday = selected - timedelta(days=selected.weekday())
    if monday > date.max - timedelta(days=6):
        raise ValidationError({"date": "Week exceeds the supported date range."})
    profile = profile_for(user)
    settings = settings_for(user)
    layout, weights = layout_for(profile)
    preferences = DietaryPreferences.objects.filter(user=user).first()
    dietary = split_preferences(preferences) if preferences else None
    try:
        target = calculate_target(profile, settings)
        week = build_week(monday, target, settings, dietary, layout, weights, training_for(user))
    except ValueError as error:
        raise ValidationError({"detail": str(error)}) from None
    return week


class PlanView(APIView):
    weekly = False

    def get(self, request):
        selected = requested_date(request.query_params)
        week = plan_for(request.user, selected)
        return Response(week if self.weekly else week["days"][selected.weekday()])


class DistributionPresetsView(PublicReadOnly, APIView):
    def get(self, request):
        return Response({
            "presets": {str(n): meal_layout(n, [])[0]["meals"] for n in WEIGHTS},
            "assumptions": ASSUMPTIONS,
            "formula_version": VERSION,
        })
