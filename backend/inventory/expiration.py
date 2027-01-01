"""Calendar policy for inventory displays, reminders and future recipe selection."""
from datetime import timedelta
from zoneinfo import ZoneInfo

from django.db.models import Case, F, Q, Value, When
from django.utils import timezone

from .models import ExpirationSource, ExpirationType, InventoryItem, ReminderPreference

WINDOW = 7
REFERENCES = ("tgk-date-marking", "ministry-stt-tett", "eu-date-marking")
STATUSES = ("unknown", "upcoming", "expiring_soon", "expires_today", "expired")

LABELS = {
    "use_by": ("Son tüketim tarihi (STT)", "Use by"),
    "best_before": ("Tavsiye edilen tüketim tarihi (TETT)", "Best before"),
    "unknown": ("Tarih türü bilinmiyor", "Unknown date type"),
}
WARNINGS = {
    "expired_use_by": ("STT geçti. Ürünü tüketmeyin.", "Past the use-by date. Do not consume."),
    "expired_best_before": ("TETT geçti. Kaliteyi, ambalajı ve saklama koşullarını kontrol edin.",
                            "Past the best-before date. Check quality, packaging and storage conditions."),
    "expired_unknown": ("Tarih geçti. Tarih türünü ve etiketi kontrol edin.",
                        "The date has passed. Check the date type and label."),
    "unknown": ("Tarih bilinmiyor. Ürün etiketini doğrulayın.", "Date unknown. Verify the product label."),
    "manual": ("Tarih tahminidir. Ürün etiketini doğrulayın.", "Estimated date. Verify the product label."),
    "check": ("Etiketi ve üreticinin saklama talimatlarını kontrol edin.",
              "Check the label and manufacturer's storage instructions."),
}
DISCLAIMER = ("Tarih bilgisi tek başına gıda güvenliğini garanti etmez.",
              "A date alone cannot guarantee food safety.")


def preferences(user):
    return ReminderPreference.objects.filter(user=user).first() or ReminderPreference(user=user)


def local_day(prefs, instant=None):
    zone = ZoneInfo(prefs.timezone) if prefs.timezone else timezone.get_current_timezone()
    return timezone.localdate(instant or timezone.now(), timezone=zone)


def request_preferences(request):
    if not hasattr(request, "_inventory_preferences"):
        request._inventory_preferences = preferences(request.user)
    return request._inventory_preferences


def today_for(request):
    if not hasattr(request, "_inventory_day"):
        request._inventory_day = local_day(request_preferences(request))
    return request._inventory_day


def date_status(days):
    if days is None:
        return "unknown"
    if days < 0:
        return "expired"
    if days == 0:
        return "expires_today"
    return "expiring_soon" if days <= WINDOW else "upcoming"


def evaluate_date(item, today, lang):
    days = (item.expiration_date - today).days if item.expiration_date else None
    status = date_status(days)
    code = item.expiration_type
    if status == "expired":
        warning = "expired_" + code
    elif days is None:
        warning = "unknown"
    elif item.expiration_date_source == ExpirationSource.MANUAL_ESTIMATE:
        warning = "manual"
    else:
        warning = "check"
    en = lang == "en"
    return {
        "expiration_status": status, "days_remaining": days,
        "expiration_type_label": LABELS[code][en],
        "requires_review": status in ("expired", "unknown") or code == ExpirationType.UNKNOWN
                           or item.expiration_date_source != ExpirationSource.PRODUCT_LABEL,
        "eligible_for_auto_recommendation": (
            days is not None and days >= 0 and code != ExpirationType.UNKNOWN
            and item.expiration_date_source == ExpirationSource.PRODUCT_LABEL
            and item.quantity is not None and item.quantity > 0 and item.ingredient.is_active
        ),
        "expiration_warning": WARNINGS[warning][en] + " " + DISCLAIMER[en],
        "reference_slugs": list(REFERENCES),
    }


def active_lots(user):
    return InventoryItem.objects.filter(user=user, ingredient__is_active=True).exclude(quantity=0)


def status_filter(status, today):
    return {
        "unknown": Q(expiration_date=None),
        "upcoming": Q(expiration_date__gt=today + timedelta(days=WINDOW)),
        "expiring_soon": Q(expiration_date__gt=today, expiration_date__lte=today + timedelta(days=WINDOW)),
        "expires_today": Q(expiration_date=today),
        "expired": Q(expiration_date__lt=today),
    }[status]


def filter_lots(rows, today, filters):
    if "expiration_status" in filters:
        rows = rows.filter(status_filter(filters["expiration_status"], today))
    if "days" in filters:
        rows = rows.filter(expiration_date__range=(today, today + timedelta(days=filters["days"])))
    for field in ("expiration_type", "storage_location"):
        if field in filters:
            rows = rows.filter(**{field: filters[field]})
    return rows


def prioritized_lots(user, today, *, days=WINDOW, filters=None):
    """Return active candidates in FEFO order. Keep lot identity, even for the same food."""
    filters = filters or {}
    rows = active_lots(user)
    if "expiration_status" not in filters:
        rows = rows.filter(expiration_date__range=(today, today + timedelta(days=days)))
    return filter_lots(rows, today, filters).order_by(F("expiration_date").asc(nulls_last=True),
                         Case(When(expiration_type="use_by", then=Value(0)), default=Value(1)), "id")


def recommendation_candidates(user, today, *, days=WINDOW):
    # Only a date-screening gate. Dietary restrictions must still be checked.
    return prioritized_lots(user, today, days=days).filter(
        expiration_date_source=ExpirationSource.PRODUCT_LABEL, quantity__gt=0,
    ).exclude(expiration_type=ExpirationType.UNKNOWN)
