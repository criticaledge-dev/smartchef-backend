from decimal import Decimal, ROUND_HALF_UP

from django.contrib.auth import get_user_model
from django.db import transaction
from rest_framework import generics
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from profiles.dietary import split_preferences
from profiles.models import DietaryPreferences, UserProfile

from .models import NutritionSettings, ScientificReference, TrainingSchedule
from .serializers import ReferenceSerializer, SettingsSerializer
from .services.constants import (
    ACTIVITY_MAPPING, ASSUMPTIONS, DEFAULT_METHOD, FORMULA_VERSION, LIMITATIONS,
    METHODS, MULTIPLIERS, REFERENCES, WARNINGS,
)
from .services.energy import calculate_energy
from .services.history import history_headers
from .services.macros import calculate_macros, macro_plan, nutrient_fields
from .services.target_constants import AMDR, DEFAULT_PRESETS, MACRO_VERSION, NUTRIENTS, PRESETS
from .services.planning import weekly_calories
from .services.targets import calculate_target


def preferred_method(user):
    return NutritionSettings.objects.filter(user=user).values_list(
        "preferred_energy_method", flat=True
    ).first() or DEFAULT_METHOD


class EnergyView(APIView):
    def get(self, request):
        try:
            profile = UserProfile.objects.get(user=request.user)
        except UserProfile.DoesNotExist:
            raise NotFound("Create a profile at /api/v1/profile/ before calculating energy.") from None
        try:
            result = calculate_energy(
                age=profile.age, sex=profile.sex, height_cm=profile.height_cm,
                weight_kg=profile.current_weight_kg, activity_level=profile.activity_level,
                method=preferred_method(request.user),
            )
        except ValueError as error:
            raise ValidationError({"detail": str(error)}) from None
        return Response(result)


def settings_for(user):
    return NutritionSettings.objects.filter(user=user).first() or NutritionSettings(user=user)


def target_for(user, settings):
    try:
        profile = UserProfile.objects.get(user=user)
    except UserProfile.DoesNotExist:
        raise NotFound("Create a profile at /api/v1/profile/ first.") from None
    try:
        return calculate_target(profile, settings)
    except ValueError as error:
        raise ValidationError({"detail": str(error)}) from None


def training_for(user):
    schedule = TrainingSchedule.objects.filter(user=user).first()
    return {
        "training_days": list(schedule.training_days.values_list("weekday", flat=True)) if schedule else [],
        "calorie_cycling_enabled": schedule.calorie_cycling_enabled if schedule else False,
        "training_day_extra_kcal": schedule.training_day_extra_kcal if schedule else None,
    }


def validate_cycling(target, settings, training):
    try:
        weekly_calories(target["target_calories"], training["training_days"], True,
                        training["training_day_extra_kcal"], settings.macro_mode)
    except ValueError as error:
        raise ValidationError({"detail": str(error)}) from None


class SettingsView(APIView):
    def get(self, request):
        return Response(SettingsSerializer(settings_for(request.user)).data)

    @transaction.atomic
    def patch(self, request):
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        settings = settings_for(request.user)
        serializer = SettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        for key, value in serializer.validated_data.items():
            setattr(settings, key, value)
        training = training_for(request.user)
        if training["calorie_cycling_enabled"]:
            validate_cycling(target_for(request.user, settings), settings, training)
        if settings.macro_mode == "custom_grams":
            target = target_for(request.user, settings)
            try:
                calculate_macros(target["target_calories"], grams=[
                    getattr(settings, name) for name in nutrient_fields("grams")
                ])
            except ValueError as error:
                raise ValidationError({"grams": str(error)}) from None
        settings.save()
        trigger = "method_changed" if "preferred_energy_method" in serializer.validated_data else "settings_changed"
        return Response(serializer.data, headers=history_headers(request.user, trigger))


class TargetView(APIView):
    def get(self, request):
        return Response(target_for(request.user, settings_for(request.user)))


class MacroView(APIView):
    def get(self, request):
        settings = settings_for(request.user)
        target = target_for(request.user, settings)
        dietary = DietaryPreferences.objects.filter(user=request.user).first()
        try:
            result = macro_plan(target, settings, split_preferences(dietary) if dietary else None)
        except ValueError as error:
            raise ValidationError({"detail": str(error)}) from None
        for name in nutrient_fields("grams"):
            result[name] = result[name].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return Response(result)


class PublicReadOnly:
    authentication_classes = []
    permission_classes = [AllowAny]


class PresetView(PublicReadOnly, APIView):
    def get(self, request):
        return Response({
            "presets": {key: dict(zip(nutrient_fields("percentage"), values))
                        for key, values in PRESETS.items()},
            "automatic": DEFAULT_PRESETS,
            "adult_amdr_percent": dict(zip(NUTRIENTS, AMDR)),
            "formula_version": MACRO_VERSION,
            "reference_slugs": {"amdr": ["health-canada-amdr", "health-canada-macronutrients"]},
            "assumptions": ["Presets and automatic mappings are SmartChef choices."],
        })


class ReferenceList(PublicReadOnly, generics.ListAPIView):
    queryset = ScientificReference.objects.all()
    serializer_class = ReferenceSerializer


class ReferenceDetail(PublicReadOnly, generics.RetrieveAPIView):
    queryset = ScientificReference.objects.all()
    serializer_class = ReferenceSerializer
    lookup_field = "slug"


class MethodsView(PublicReadOnly, APIView):
    def get(self, request):
        return Response({
            "default": DEFAULT_METHOD,
            "methods": METHODS,
            "formula_version": FORMULA_VERSION,
            "reference_slugs": REFERENCES,
            "activity_mapping": ACTIVITY_MAPPING,
            "activity_multipliers": MULTIPLIERS,
            "assumptions": ASSUMPTIONS,
            "limitations": LIMITATIONS,
            "warnings": WARNINGS,
        })
