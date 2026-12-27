from decimal import Decimal
from typing import Protocol
from datetime import date


class NutrientProvider(Protocol):
    def daily_totals(self, user_id, day: date) -> dict[str, Decimal | None] | None:
        """Return complete daily totals only. Missing or partial metrics must be null."""
        ...


def nutrient_targets(calories):
    energy = Decimal(str(calories))
    if not energy.is_finite() or energy <= 0:
        raise ValueError("A positive daily energy value is required.")
    tenth = energy * Decimal("0.10")
    who = "who-healthy-diet"
    fda = "fda-added-sugars"

    def reference(value, unit, comparison, formula, source, limitations):
        return dict(value=value, unit=unit, comparison=comparison, formula=formula,
                    reference_slug=source, limitations=limitations)

    return {
        "dietary_fiber_g": reference(Decimal(25), "g", "minimum", ">= 25 g/day", who,
                                     "Naturally occurring dietary fibre in foods."),
        "sodium_mg": reference(Decimal(2000), "mg", "strict_maximum", "< 2000 mg/day", who,
                               "Sodium is not the same quantity as salt."),
        "saturated_fat_g": reference(tenth / 9, "g", "maximum", "<= adjusted_calories × 0.10 / 9", who,
                                    "Upper boundary, not an intake goal."),
        "total_sugars_g": reference(None, "g", "informational", None, fda,
                                    "Tracking only. No universal limit assigned."),
        "added_sugars_g": reference(tenth / 4, "g", "strict_maximum", "< adjusted_calories × 0.10 / 4", fda,
                                    "Requires separate added sugar data."),
        "free_sugars_g": reference(tenth / 4, "g", "strict_maximum", "< adjusted_calories × 0.10 / 4", who,
                                   "Do not infer from total or added sugars."),
    }


def nutrient_summary(targets, user_id, day, provider: NutrientProvider | None = None):
    totals = provider.daily_totals(user_id, day) if provider is not None else None
    summary = {}
    for name, ref in targets.items():
        consumed = totals.get(name) if totals is not None else None
        remaining = None
        status = "unknown"
        kind, limit = ref["comparison"], ref["value"]
        if consumed is not None:
            consumed = Decimal(str(consumed))
            if not consumed.is_finite() or consumed < 0:
                raise ValueError("Nutrient totals must be nonnegative and finite.")
            if kind == "informational":
                status = "informational"
            else:
                remaining = max(Decimal(0), limit - consumed)
                if kind == "minimum":
                    status = "minimum_met" if consumed >= limit else "below_minimum"
                elif kind == "strict_maximum":
                    status = "at_or_above_limit" if consumed >= limit else "below_limit"
                else:
                    status = "above_limit" if consumed > limit else "within_limit"
        summary[name] = {**ref, "consumed": consumed, "remaining": remaining, "status": status}
    return {"tracking_available": totals is not None, "nutrients": summary}
