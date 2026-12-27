from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.filters import OrderingFilter
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from profiles.models import UserProfile

from .models import CalculationSnapshot, GoalPeriod
from .services.analytics import METRICS, chart, daily_weights, time_filter, weight_summary, weights
from .services.history import capture
from .services.progress import progress, trend


class DateRange(serializers.Serializer):
    range = serializers.ChoiceField(choices=["7", "30", "90", "180", "365", "all", "custom"], required=False)
    start_date = serializers.DateField(input_formats=["%Y-%m-%d"], required=False)
    end_date = serializers.DateField(input_formats=["%Y-%m-%d"], required=False)

    def bounds(self):
        self.is_valid(raise_exception=True)
        data = self.validated_data
        start, end = data.get("start_date"), data.get("end_date")
        window = data.get("range")
        if window == "custom" and not (start and end):
            raise ValidationError("Custom range requires start_date and end_date.")
        if start or end:
            if window not in (None, "custom"):
                raise ValidationError("Choose a day range or explicit dates.")
            if (start and end and start > end) or end == date.max or start == date.min:
                raise ValidationError("Invalid date range.")
            return start, end
        today = timezone.localdate()
        if window and window != "all":
            return today - timedelta(days=int(window) - 1), today
        return None, None


class ChartParams(DateRange):
    metric = serializers.ChoiceField(choices=["weight", "goal_progress", "water_intake_ml", *METRICS])
    aggregation = serializers.ChoiceField(choices=["daily", "weekly", "monthly"], default="daily")


class SnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = CalculationSnapshot
        exclude = ("user", "input_fingerprint")


class GoalSerializer(serializers.ModelSerializer):
    class Meta:
        model = GoalPeriod
        exclude = ("user",)


class HistoryPagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class HistoryList(generics.ListAPIView):
    serializer_class = SnapshotSerializer
    pagination_class = HistoryPagination
    filter_backends = [OrderingFilter]
    ordering_fields = ["effective_date", "calculated_at"]
    ordering = ["-calculated_at", "-id"]

    def get_queryset(self):
        start, end = DateRange(data=self.request.query_params).bounds()
        rows = CalculationSnapshot.objects.filter(user=self.request.user)
        if start:
            rows = rows.filter(effective_date__gte=start)
        if end:
            rows = rows.filter(effective_date__lte=end)
        return rows


class GoalList(HistoryList):
    serializer_class = GoalSerializer
    ordering_fields = ["started_at", "ended_at"]
    ordering = ["-started_at", "-id"]

    def get_queryset(self):
        start, end = DateRange(data=self.request.query_params).bounds()
        return time_filter(GoalPeriod.objects.filter(user=self.request.user), "started_at", start, end)


class HistoryDetail(generics.RetrieveAPIView):
    serializer_class = SnapshotSerializer

    def get_queryset(self):
        return CalculationSnapshot.objects.filter(user=self.request.user)


class ManualSnapshot(APIView):
    @transaction.atomic
    def post(self, request):
        if request.data:
            raise ValidationError("Snapshot uses current profile data only. Send an empty body.")
        snapshot, created, reason = capture(request.user.pk, "manual")
        if reason:
            raise ValidationError({"detail": reason})
        return Response(SnapshotSerializer(snapshot).data, status=201 if created else 200)


def current_goal(user):
    profile = UserProfile.objects.filter(user=user).first()
    if not profile:
        raise NotFound("Create a profile first.")
    return profile, GoalPeriod.objects.filter(user=user).first()


class ProgressView(APIView):
    def get(self, request):
        profile, period = current_goal(request.user)
        if not period:
            raise NotFound("No tracked goal. POST /api/v1/nutrition/history/snapshot/ to start tracking.")
        result = progress(period.goal_type, period.starting_weight_kg, profile.current_weight_kg,
                          period.target_weight_kg)
        result.update(goal_status=period.status, goal_type=period.goal_type, goal_id=period.pk,
                      days_since_start=(timezone.localdate() - timezone.localdate(period.started_at)).days)
        return Response(result)


class WeightAnalytics(APIView):
    def get(self, request):
        start, end = DateRange(data=request.query_params).bounds()
        return Response({"start_date": start, "end_date": end,
                         **weight_summary(request.user, start, end)})


class TrendView(APIView):
    def get(self, request):
        profile, period = current_goal(request.user)
        today = timezone.localdate()
        points = []
        if period and period.status == "active":
            rows = weights(request.user, today - timedelta(days=89), today).filter(
                recorded_at__gte=period.started_at, recorded_at__lte=timezone.now()
            )
            points = [(day, kg) for day, kg, _ in daily_weights(rows)]
        return Response(trend(points, period, profile.current_weight_kg, today))


class ChartView(APIView):
    def get(self, request):
        params = ChartParams(data=request.query_params)
        start, end = params.bounds()
        data = params.validated_data
        return Response({"start_date": start, "end_date": end,
                         **chart(request.user, start, end, data["metric"], data["aggregation"])})
