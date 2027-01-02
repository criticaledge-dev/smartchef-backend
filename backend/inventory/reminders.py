"""In-app reminders. A checkpoint belongs to a user, a lot and a particular date label."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import DateField, ExpressionWrapper, F, Q, Value

from .expiration import active_lots, local_day, preferences
from .models import Reminder, ReminderType


def invalidate(item):
    """Called with the lot locked inside the transaction that changed it."""
    pending = Reminder.objects.filter(item=item, user_id=item.user_id, read_at=None)
    if item.quantity != 0 and item.expiration_date:
        pending = pending.exclude(
            ingredient_id=item.ingredient_id, expiration_date=item.expiration_date,
            expiration_type=item.expiration_type, expiration_date_source=item.expiration_date_source,
        )
    pending.delete()


def schedule(prefs):
    if not prefs.enabled:
        return {}
    rules = {days: ReminderType.EXPIRING_SOON for days in prefs.days_before}
    if prefs.same_day:
        rules[0] = ReminderType.EXPIRES_TODAY
    if prefs.notify_expired:
        rules[-1] = ReminderType.EXPIRED
    return rules


def visible_reminders(user, prefs, today):
    rows = Reminder.objects.filter(
        user=user, item__user=user, item__ingredient__is_active=True,
        ingredient_id=F("item__ingredient_id"), expiration_date=F("item__expiration_date"),
        expiration_type=F("item__expiration_type"), expiration_date_source=F("item__expiration_date_source"),
    ).exclude(item__quantity=0)
    # A read reminder is historical. Never present an earlier stage as a pending warning.
    rules = schedule(prefs)
    scheduled = ExpressionWrapper(Value(today) + F("days_before"), output_field=DateField())
    pending = (Q(days_before=-1, expiration_date__lt=today) |
               Q(days_before=0, expiration_date=today) |
               Q(days_before__gt=0, expiration_date__gt=today, expiration_date__lte=scheduled))
    return rows.filter(Q(read_at__isnull=False) | (pending & Q(days_before__in=list(rules))))


def purge_pending(user, prefs, today):
    valid = visible_reminders(user, prefs, today).order_by().values("id")
    return Reminder.objects.filter(user=user, read_at=None).exclude(pk__in=valid).delete()[0]


def lock_owner(user):
    return get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)


@transaction.atomic
def generate_for_user(user, *, instant=None):
    lock_owner(user)
    prefs = preferences(user)
    today = local_day(prefs, instant)
    rules = schedule(prefs)
    if not rules:
        return 0, purge_pending(user, prefs, today)
    dates = {today + timedelta(days=d): d for d in rules if d >= 0}
    due = Q(expiration_date__in=dates)
    if -1 in rules:
        due |= Q(expiration_date__lt=today)

    # Recheck the current lot after waiting for PATCH, removal or a stock debit.
    lots = active_lots(user).filter(due).order_by("pk").select_for_update(of=("self",))
    rows = []
    for item in lots:
        offset = dates.get(item.expiration_date, -1)
        rows.append(Reminder(
            user=user, item=item, ingredient_id=item.ingredient_id, expiration_date=item.expiration_date,
            expiration_type=item.expiration_type, expiration_date_source=item.expiration_date_source,
            reminder_type=rules[offset], days_before=offset,
        ))
    discarded = purge_pending(user, prefs, today)
    if not rows:
        return 0, discarded
    existing = Reminder.objects.filter(user=user, item_id__in=[r.item_id for r in rows]).values_list(
        "item_id", "ingredient_id", "expiration_date", "expiration_type", "expiration_date_source", "days_before")
    seen = set(existing)
    pending = [row for row in rows if (row.item_id, row.ingredient_id, row.expiration_date, row.expiration_type,
                                       row.expiration_date_source, row.days_before) not in seen]
    Reminder.objects.bulk_create(pending, batch_size=500)
    return len(pending), discarded



def invalidate_depleted(user, lot_ids):
    """Zero-balance branch of invalidate for a batch of locked lots."""
    Reminder.objects.filter(user=user, item_id__in=lot_ids, read_at=None).delete()
