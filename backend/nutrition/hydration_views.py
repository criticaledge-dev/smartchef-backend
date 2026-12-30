from datetime import UTC, date

from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from .history_views import DateRange, HistoryPagination
from .models import HydrationSettings, WaterGoalVersion, WaterIntake
from .plan_views import plan_for, requested_date
from .services.hydration import QUICK_ADD, coverage, daily, entries, grouped_water, water_days
from .services.nutrients import nutrient_summary, nutrient_targets


class WaterInput(serializers.ModelSerializer):
    def validate(self, attrs):
        allowed = {key for key, field in self.fields.items() if not field.read_only}
        if not attrs or set(self.initial_data) - allowed:
            raise ValidationError("Supply editable fields only.")
        return attrs


class SettingsSerializer(WaterInput):
    class Meta:
        model = HydrationSettings
        fields = ("tracking_enabled", "daily_water_goal_ml")


class EntrySerializer(WaterInput):
    class Meta:
        model = WaterIntake
        fields = ("id", "amount_ml", "consumed_at", "client_request_id", "created_at", "updated_at")
        extra_kwargs = {"client_request_id": {"allow_blank": False}}

    def validate_consumed_at(self, value):
        # Compare instants with PostgreSQL even when local wall time repeats.
        value = value.astimezone(UTC)
        if value > timezone.now():
            raise ValidationError("Consumption cannot be recorded in the future.")
        return value

    def validate_client_request_id(self, value):
        if self.instance is not None:
            raise ValidationError("The request ID cannot be changed.")
        return value


def settings_response(settings):
    return Response({**SettingsSerializer(settings).data, "quick_add_ml": QUICK_ADD,
                     "reference_slugs": ["efsa-water-2010"],
                     "limitations": ["EFSA total water includes food and beverages. Set your own drinking-water goal."]})


class HydrationSettingsView(APIView):
    def get(self, request):
        settings = HydrationSettings.objects.filter(user=request.user).first() or HydrationSettings()
        return settings_response(settings)

    @transaction.atomic
    def patch(self, request):
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        settings = HydrationSettings.objects.filter(user=request.user).first()
        previous = settings.daily_water_goal_ml if settings else None
        serializer = SettingsSerializer(settings, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        settings = serializer.save(user=request.user)
        if previous != settings.daily_water_goal_ml:
            WaterGoalVersion.objects.update_or_create(
                user=request.user, effective_date=timezone.localdate(),
                defaults={"daily_water_goal_ml": settings.daily_water_goal_ml},
            )
        return settings_response(settings)


def water_date(params):
    day = requested_date(params)
    if day in (date.min, date.max):
        raise ValidationError("Date outside the supported range.")
    return day


def bounds(params):
    if "date" in params:
        if {"range", "start_date", "end_date"} & set(params):
            raise ValidationError("Choose date or a date range.")
        day = water_date(params)
        return day, day
    return DateRange(data=params).bounds()


class EntryList(APIView):
    def get(self, request):
        rows = entries(request.user, *bounds(request.query_params))
        paginator = HistoryPagination()
        page = paginator.paginate_queryset(rows, request)
        return paginator.get_paginated_response(EntrySerializer(page, many=True).data)

    @transaction.atomic
    def post(self, request):
        serializer = EntrySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        get_user_model().objects.select_for_update().get(pk=request.user.pk)
        key = data.get("client_request_id")
        if key:
            existing = WaterIntake.objects.filter(user=request.user, client_request_id=key).first()
            if existing:
                if any(getattr(existing, field) != value for field, value in data.items()):
                    return Response({"detail": "Request ID already used for different values."}, status=409)
                return Response(EntrySerializer(existing).data)
        if HydrationSettings.objects.filter(user=request.user, tracking_enabled=False).exists():
            raise ValidationError("Enable water tracking to add entries.")
        serializer.save(user=request.user)
        return Response(serializer.data, status=201)


class EntryDetail(APIView):
    @transaction.atomic
    def patch(self, request, pk):
        entry = get_object_or_404(WaterIntake.objects.select_for_update(), user=request.user, pk=pk)
        serializer = EntrySerializer(entry, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def delete(self, request, pk):
        entry = get_object_or_404(WaterIntake, user=request.user, pk=pk)
        entry.delete()
        return Response(status=204)


class WaterDaily(APIView):
    def get(self, request):
        return Response(daily(request.user, water_date(request.query_params)))


class WaterHistory(APIView):
    def get(self, request):
        start, end = bounds(request.query_params)
        aggregation = request.query_params.get("aggregation", "daily")
        if aggregation not in ("daily", "weekly", "monthly"):
            raise ValidationError("Choose daily, weekly or monthly.")
        days = water_days(request.user, start, end)
        rows = grouped_water(days, aggregation, start, end)
        paginator = HistoryPagination()
        page = paginator.paginate_queryset(rows[::-1], request)
        response = paginator.get_paginated_response(page)
        response.data.update(aggregation=aggregation, summary=coverage(days, start, end))
        return response


class NutrientsView(APIView):
    summary = False

    def get(self, request):
        selected = requested_date(request.query_params)
        plan = plan_for(request.user, selected)["days"][selected.weekday()]
        targets = nutrient_targets(plan["adjusted_calories"])
        payload = nutrient_summary(targets, request.user.pk, selected) if self.summary else {"nutrients": targets}
        return Response({
            **payload, "date": selected, "day_type": plan["day_type"],
            "adjusted_calories": plan["adjusted_calories"], "warnings": plan["warnings"],
            "formula_version": "additional-nutrients-1.0",
            "assumptions": ["Energy-based reference values use the planned day, not measured intake."],
        })
