import hashlib
import json
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from profiles.dietary import split_preferences
from profiles.models import DietaryPreferences, UserProfile

from ..models import CalculationSnapshot, GoalPeriod, NutritionSettings
from .constants import FORMULA_VERSION
from .energy import calculate_energy
from .macros import macro_plan, nutrient_fields
from .progress import progress
from .target_constants import MACRO_VERSION, TARGET_VERSION
from .targets import calculate_target


def canonical(value):
    if isinstance(value, Decimal):
        fixed = format(value, "f")
        return fixed.rstrip("0").rstrip(".") if "." in fixed else fixed
    if isinstance(value, dict):
        return {key: canonical(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [canonical(item) for item in value]
    return value


def fingerprint(inputs):
    payload = json.dumps(canonical(inputs), sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def sync_goal(profile, started_at):
    period = GoalPeriod.objects.filter(user_id=profile.user_id).first()
    if not period or (period.goal_type, period.target_weight_kg) != (profile.goal, profile.target_weight_kg):
        if period and period.status == "active":
            period.status = "replaced"
            period.ended_at = started_at
            period.save(update_fields=["status", "ended_at"])
        GoalPeriod.objects.create(
            user_id=profile.user_id, goal_type=profile.goal, started_at=started_at,
            starting_weight_kg=profile.current_weight_kg, target_weight_kg=profile.target_weight_kg,
        )
    elif period.status == "active" and progress(
        period.goal_type, period.starting_weight_kg, profile.current_weight_kg, period.target_weight_kg
    )["goal_reached"]:
        period.status = "completed"
        period.ended_at = timezone.now()
        period.save(update_fields=["status", "ended_at"])


def active_settings(settings, dietary):
    data = {key: getattr(settings, key) for key in ("preferred_energy_method", "calorie_mode", "macro_mode")}
    if settings.calorie_mode == "manual":
        data["manual_calories"] = settings.manual_calories
    if settings.macro_mode == "preset":
        data["macro_preset"] = settings.macro_preset
    if settings.macro_mode.startswith("custom_"):
        for field in nutrient_fields(settings.macro_mode.removeprefix("custom_")):
            data[field] = getattr(settings, field)
    data["special_diets"] = {
        group: sorted(dietary[group]["special_diets"]) if dietary else [] for group in ("hard", "soft")
    }
    return data


@transaction.atomic
def capture(user_id, trigger, *, started_at=None):
    """Serialize all writers on the account, comparing only with its latest snapshot."""
    get_user_model().objects.select_for_update().only("pk").get(pk=user_id)
    profile = UserProfile.objects.filter(user_id=user_id).first()
    if profile is None:
        return None, False, "Create a physical profile first."
    now = timezone.now()
    sync_goal(profile, started_at or now)
    settings = NutritionSettings.objects.filter(user_id=user_id).first() or NutritionSettings(user_id=user_id)
    preferences = DietaryPreferences.objects.filter(user_id=user_id).first()
    dietary = split_preferences(preferences) if preferences else None
    inputs = {field: getattr(profile, field) for field in (
        "age", "sex", "height_cm", "current_weight_kg", "target_weight_kg", "activity_level", "goal"
    )}
    choices = active_settings(settings, dietary)
    versions = {"energy": FORMULA_VERSION, "targets": TARGET_VERSION, "macros": MACRO_VERSION}
    digest = fingerprint([inputs, choices, versions])
    latest = CalculationSnapshot.objects.filter(user_id=user_id).first()
    if latest and latest.input_fingerprint == digest:
        return latest, False, None
    try:
        energy = calculate_energy(
            age=inputs["age"], sex=profile.sex, height_cm=profile.height_cm,
            weight_kg=profile.current_weight_kg, activity_level=profile.activity_level,
            method=settings.preferred_energy_method,
        )
    except ValueError as error:
        return None, False, str(error)

    target = macros = None
    warnings = list(energy["warnings"])
    refs = set()
    try:
        target = calculate_target(profile, settings)
        macros = macro_plan(target, settings, dietary)
    except ValueError as error:
        # A conflict can invalidate only the downstream results.
        warnings.append(str(error))
    for result in (energy, target, macros):
        if result:
            warnings.extend(result["warnings"])
            for slugs in result["reference_slugs"].values():
                refs.update(slugs)
    snapshot = CalculationSnapshot.objects.create(
        user_id=user_id, trigger=trigger, calculated_at=now, effective_date=timezone.localdate(now),
        input_fingerprint=digest, formula_versions=versions, reference_slugs=sorted(refs),
        warnings=list(dict.fromkeys(warnings)), profile_snapshot=canonical(inputs),
        settings_snapshot=canonical(choices), energy_result=canonical(energy),
        calorie_target_result=canonical(target), macro_result=canonical(macros),
    )
    return snapshot, True, None


def history_headers(user, trigger, *, started_at=None):
    snapshot, created, reason = capture(user.pk, trigger, started_at=started_at)
    if reason:
        status = "unavailable"
    elif not created:
        status = "unchanged"
    else:
        status = "created" if snapshot.macro_result else "partial"
    return {"X-Calculation-Snapshot": status}
