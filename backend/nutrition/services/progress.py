from datetime import timedelta
from decimal import Decimal, ROUND_CEILING


def progress(goal, start, current, target):
    change = current - start
    result = dict(starting_weight=start, current_weight=current, target_weight=target,
                  weight_change=change, remaining_weight=None, raw_progress_percentage=None,
                  display_progress_percentage=None, goal_reached=None, explanation=None)
    if goal == "maintain":
        result["explanation"] = "Maintenance tracks weight change, not percentage completion."
    elif goal == "build_muscle":
        result["explanation"] = "Body weight alone does not measure muscle gain."
    elif target is None:
        result["explanation"] = "Set a target weight to calculate progress."
    elif target == start:
        result["explanation"] = "Start and target are equal. No progress interval exists."
    elif (goal == "lose_weight") != (target < start):
        result["explanation"] = "Target direction conflicts with this goal."
    else:
        raw = Decimal(change) * 100 / (target - start)
        result.update(raw_progress_percentage=raw, display_progress_percentage=min(100, max(0, raw)),
                      remaining_weight=max(0, target - current if target > start else current - target),
                      goal_reached=raw >= 100)
    return result


def trend(points, period, current, today):
    """Fit daily observations (date, kg) ordered by date, within one goal period."""
    span = (points[-1][0] - points[0][0]).days if points else 0
    n = len(points)
    result = dict(trend_kg_per_week=None, trend_direction=None, observation_days=span,
                  sample_count=n, estimated_goal_date=None, estimate_available=False,
                  unavailable_reason=None, reference_slugs=["hall-2011"],
                  limitations=["Weight can change nonlinearly. A continued linear trend is not guaranteed.",
                               "This is not a medical prediction or an implementation of the Hall model."])

    def unavailable(reason):
        return {**result, "unavailable_reason": reason}

    if period is None:
        return unavailable("no_goal")
    if period.goal_type not in ("lose_weight", "gain_weight"):
        return unavailable("unsupported_goal")
    if period.target_weight_kg is None:
        return unavailable("missing_target")
    state = progress(period.goal_type, period.starting_weight_kg, current, period.target_weight_kg)
    if period.status == "completed" or state["goal_reached"]:
        return unavailable("goal_reached")
    if period.status != "active":
        return unavailable("inactive_goal")
    if state["goal_reached"] is None:
        return unavailable("invalid_target")
    if n < 7 or span < 21:
        return unavailable("insufficient_data")

    xs = [(day - points[0][0]).days for day, _ in points]
    ys = [Decimal(weight) for _, weight in points]
    sx, sy = sum(xs), sum(ys)
    numerator = n * sum(x * y for x, y in zip(xs, ys)) - sx * sy
    denominator = n * sum(x * x for x in xs) - sx * sx
    weekly = numerator * 7 / denominator
    result["trend_kg_per_week"] = weekly
    if abs(weekly) < Decimal("0.01"):
        result["trend_direction"] = "stable"
        return unavailable("near_zero_slope")
    result["trend_direction"] = "decreasing" if weekly < 0 else "increasing"
    if (period.goal_type == "lose_weight") != (weekly < 0):
        return unavailable("wrong_direction")
    # Solve through the centroid without rounding a recurring daily slope before ceil.
    crossing = ((n * period.target_weight_kg - sy) * denominator + sx * numerator) / (n * numerator)
    offset = int(crossing.to_integral_value(rounding=ROUND_CEILING)) - (today - points[0][0]).days
    if offset <= 0:
        return unavailable("projection_in_past")
    if offset > 730:
        return unavailable("projection_too_distant")
    return {**result, "estimate_available": True, "estimated_goal_date": today + timedelta(days=offset)}
