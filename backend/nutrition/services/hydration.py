from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.db.models.functions import TruncDate

from ..models import WaterGoalVersion, WaterIntake
from .analytics import time_filter

QUICK_ADD = (100, 200, 250, 330, 500, 750, 1000)


def entries(user, start, end):
    return time_filter(WaterIntake.objects.filter(user=user), "consumed_at", start, end)


def daily_totals(user, start, end):
    return list(entries(user, start, end).annotate(day=TruncDate("consumed_at"))
                .values("day").annotate(total=Sum("amount_ml")).order_by("day")
                .values_list("day", "total"))


def day_result(day, total, goal):
    result = dict(date=day, total_ml=total, daily_water_goal_ml=goal, remaining_ml=None,
                  excess_ml=None, raw_progress_percentage=None, display_progress_percentage=None,
                  goal_reached=None)
    if total is not None and goal is not None:
        raw = Decimal(total) * 100 / goal
        result.update(remaining_ml=max(0, goal - total), excess_ml=max(0, total - goal),
                      raw_progress_percentage=raw, display_progress_percentage=min(100, raw),
                      goal_reached=total >= goal)
    return result


def daily(user, day):
    goal = WaterGoalVersion.objects.filter(user=user, effective_date__lte=day).order_by(
        "-effective_date").values_list("daily_water_goal_ml", flat=True).first()
    total = entries(user, day, day).aggregate(total=Sum("amount_ml"))["total"]
    return day_result(day, total, goal)


def water_days(user, start, end):
    totals = daily_totals(user, start, end)
    if not totals:
        return []
    versions = WaterGoalVersion.objects.filter(user=user, effective_date__lte=totals[-1][0])
    changes = iter(versions.order_by("effective_date").values_list("effective_date", "daily_water_goal_ml"))
    upcoming = next(changes, None)
    goal = None
    days = []
    for day, total in totals:
        while upcoming and upcoming[0] <= day:
            goal = upcoming[1]
            upcoming = next(changes, None)
        days.append(day_result(day, total, goal))
    return days


def coverage(days, start, end):
    first = start or (days[0]["date"] if days else None)
    last = end or (days[-1]["date"] if days else None)
    total = sum(row["total_ml"] for row in days) if days else None
    return {
        "start_date": first, "end_date": last,
        "calendar_days": (last - first).days + 1 if first and last else None,
        "recorded_days": len(days), "total_ml": total,
        "daily_average_ml": Decimal(total) / len(days) if days else None,
        "days_with_goal": sum(row["goal_reached"] is not None for row in days),
        "days_goal_reached": sum(row["goal_reached"] is True for row in days),
    }


def grouped_water(days, aggregation, start, end):
    if aggregation == "daily":
        return days
    groups = defaultdict(list)
    for row in days:
        day = row["date"]
        period = day - timedelta(days=day.weekday()) if aggregation == "weekly" else day.replace(day=1)
        groups[period].append(row)
    results = []
    for period, rows in groups.items():
        if aggregation == "weekly":
            last = period + timedelta(days=6)
        else:
            last = (period.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        bounds = max(period, start or days[0]["date"]), min(last, end or days[-1]["date"])
        results.append({"date": period, **coverage(rows, *bounds)})
    return results


def water_chart(user, start, end, aggregation):
    days = water_days(user, start, end)
    groups = grouped_water(days, aggregation, start, end)
    return {
        "metric": "water_intake_ml", "unit": "ml", "aggregation": aggregation,
        "coverage": coverage(days, start, end),
        "data_points": [{"date": row["date"], "value": row["total_ml"],
                         "recorded_days": row.get("recorded_days", 1)} for row in groups],
    }
