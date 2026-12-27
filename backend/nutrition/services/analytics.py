from collections import defaultdict
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models.functions import TruncDate
from django.utils import timezone

from profiles.models import WeightHistory

from ..models import CalculationSnapshot, GoalPeriod
from .progress import progress

METRICS = {
    "estimated_energy": ("energy_result", "selected_energy_kcal", "kcal/day"),
    "calorie_target": ("calorie_target_result", "target_calories", "kcal/day"),
    "protein_target": ("macro_result", "protein_grams", "g/day"),
    "carbohydrate_target": ("macro_result", "carbohydrate_grams", "g/day"),
    "fat_target": ("macro_result", "fat_grams", "g/day"),
}


def midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min))


def time_filter(rows, field, start, end):
    if start:
        rows = rows.filter(**{field + "__gte": midnight(start)})
    if end:
        rows = rows.filter(**{field + "__lt": midnight(end + timedelta(days=1))})
    return rows


def weights(user, start, end):
    return time_filter(WeightHistory.objects.filter(user=user), "recorded_at", start, end)


def daily_weights(rows):
    return rows.annotate(day=TruncDate("recorded_at")).order_by(
        "day", "-recorded_at", "-pk"
    ).distinct("day").values_list("day", "weight_kg", "recorded_at")


def average(values):
    return sum(values) / len(values) if values else None


def aggregate(points, aggregation):
    groups = defaultdict(list)
    for day, value in points:
        if aggregation == "weekly":
            day -= timedelta(days=day.weekday())
        elif aggregation == "monthly":
            day = day.replace(day=1)
        groups[day].append(value)
    return [{"date": day, "value": average(values)} for day, values in sorted(groups.items())]


def weight_summary(user, start, end):
    rows = weights(user, start, end)
    points = [(day, kg) for day, kg, _ in daily_weights(rows)]
    values = [kg for _, kg in points]
    return {
        "starting_weight": values[0] if values else None,
        "latest_weight": values[-1] if values else None,
        "minimum_weight": min(values, default=None),
        "maximum_weight": max(values, default=None),
        "average_weight": average(values),
        "total_change": values[-1] - values[0] if values else None,
        "measurement_count": rows.count(),
        "distinct_measurement_days": len(values),
        "weekly_average": aggregate(points, "weekly"),
        "monthly_average": aggregate(points, "monthly"),
    }


def goal_points(user, start, end):
    periods = iter(GoalPeriod.objects.filter(user=user).order_by("started_at"))
    upcoming = next(periods, None)
    period = None
    for day, kg, stamp in daily_weights(weights(user, start, end)):
        while upcoming and upcoming.started_at <= stamp:
            period = upcoming
            upcoming = next(periods, None)
        if not period or (period.ended_at and stamp > period.ended_at):
            continue
        value = progress(period.goal_type, period.starting_weight_kg, kg,
                         period.target_weight_kg)["display_progress_percentage"]
        if value is not None:
            yield day, value


def chart(user, start, end, metric, aggregation):
    if metric == "water_intake_ml":
        from .hydration import water_chart

        return water_chart(user, start, end, aggregation)
    if metric == "weight":
        unit = "kg"
        points = ((day, kg) for day, kg, _ in daily_weights(weights(user, start, end)))
    elif metric == "goal_progress":
        unit = "%"
        points = goal_points(user, start, end)
    else:
        field, key, unit = METRICS[metric]
        rows = CalculationSnapshot.objects.filter(user=user)
        if start:
            rows = rows.filter(effective_date__gte=start)
        if end:
            rows = rows.filter(effective_date__lte=end)
        latest = rows.order_by("effective_date", "-calculated_at", "-id").distinct("effective_date")
        pairs = latest.values_list("effective_date", field + "__" + key)
        points = ((day, Decimal(value)) for day, value in pairs if value is not None)
    return {"metric": metric, "unit": unit, "aggregation": aggregation,
            "data_points": aggregate(points, aggregation)}
