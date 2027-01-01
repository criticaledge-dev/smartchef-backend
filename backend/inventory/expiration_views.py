from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.db import transaction
from django.db.models import Count, Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics, serializers
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.localization import language

from .expiration import (
    STATUSES, WINDOW, active_lots, evaluate_date, filter_lots, local_day, preferences, prioritized_lots,
    request_preferences, status_filter, today_for,
)
from .models import ExpirationType, ReminderPreference, ReminderType, StorageLocation
from .reminders import lock_owner, purge_pending, visible_reminders
from .serializers import ItemOutput, ListParams, StrictFields
from .views import InventoryPages, hydrated, named_foods


def query(request, schema):
    params = request.query_params
    if any(len(params.getlist(k)) != 1 for k in params):
        raise serializers.ValidationError("Repeated query parameter.")
    serializer = schema(data=params.dict())
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class ExpiryFilters(StrictFields):
    days = serializers.IntegerField(min_value=0, max_value=365, required=False)
    expiration_type = serializers.ChoiceField(choices=ExpirationType, required=False)
    expiration_status = serializers.ChoiceField(choices=STATUSES, required=False)
    storage_location = serializers.ChoiceField(choices=StorageLocation, required=False)
    page = ListParams().fields["page"]
    page_size = ListParams().fields["page_size"]
    lang = ListParams().fields["lang"]
    format = serializers.CharField(required=False)


class Expiring(generics.ListAPIView):
    pagination_class = InventoryPages
    serializer_class = ItemOutput

    def get_queryset(self):
        params = query(self.request, ExpiryFilters)
        rows = prioritized_lots(self.request.user, today_for(self.request), days=params.get("days", WINDOW), filters=params)
        return hydrated(rows, self.request)


class ExpirationSummary(APIView):
    def get(self, request):
        params = query(request, ExpiryFilters)
        prefs = preferences(request.user)
        today = local_day(prefs)
        lots = filter_lots(active_lots(request.user), today, params)
        counts = lots.aggregate(**{status: Count("pk", filter=status_filter(status, today)) for status in STATUSES})
        alerts = filtered_inbox(request.user, prefs, today, params).filter(read_at=None)
        return Response(dict(local_date=today, expired_count=counts["expired"], expires_today_count=counts["expires_today"],
                             expiring_soon_count=counts["expiring_soon"], upcoming_count=counts["upcoming"],
                             unknown_count=counts["unknown"], unread_reminder_count=alerts.count()))


class PreferencesInput(StrictFields):
    enabled = serializers.BooleanField(required=False)
    days_before = serializers.ListField(child=serializers.IntegerField(min_value=0, max_value=365),
                                        required=False, allow_empty=True, max_length=365)
    same_day = serializers.BooleanField(required=False)
    notify_expired = serializers.BooleanField(required=False)
    timezone = serializers.CharField(max_length=64, required=False)

    def validate_timezone(self, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise serializers.ValidationError("Choose an IANA time zone.") from None
        return value

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Supply a preference.")
        if "days_before" in data:
            offsets = set(data["days_before"])
            if 0 in offsets:
                if data.get("same_day") is False:
                    raise serializers.ValidationError({"same_day": "Cannot disable day zero and include it."})
                data["same_day"] = True
                offsets.remove(0)
            data["days_before"] = sorted(offsets, reverse=True)
        return data


def preference_response(prefs):
    return Response(dict(enabled=prefs.enabled, days_before=prefs.days_before, same_day=prefs.same_day,
                         notify_expired=prefs.notify_expired,
                         timezone=prefs.timezone or timezone.get_current_timezone_name()))


class Preferences(APIView):
    def get(self, request):
        return preference_response(preferences(request.user))

    @transaction.atomic
    def patch(self, request):
        serializer = PreferencesInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        lock_owner(request.user)
        prefs, _ = ReminderPreference.objects.update_or_create(user=request.user, defaults=serializer.validated_data)
        purge_pending(request.user, prefs, local_day(prefs))
        return preference_response(prefs)


class InboxFilters(ExpiryFilters):
    unread_only = serializers.BooleanField(required=False)
    ingredient_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    reminder_type = serializers.ChoiceField(choices=ReminderType, required=False)


def filtered_inbox(user, prefs, today, params):
    rows = visible_reminders(user, prefs, today)
    for key in ("ingredient_id", "reminder_type"):
        if key in params:
            rows = rows.filter(**{key: params[key]})
    if "storage_location" in params:
        rows = rows.filter(item__storage_location=params["storage_location"])
    if params.get("unread_only"):
        rows = rows.filter(read_at=None)
    return filter_lots(rows, today, params)


TITLES = {
    "expiring_soon": ("Tarihi yaklaşıyor", "Date approaching"),
    "expires_today": ("Tarihi bugün doluyor", "Date is today"),
    "expired": ("Tarihi geçti", "Date has passed"),
}


class InboxOutput(serializers.Serializer):
    def to_representation(self, obj):
        request = self.context["request"]
        lang = language(request)
        data = evaluate_date(obj.item, today_for(request), lang)
        data.update(id=str(obj.pk), inventory_item_id=str(obj.item_id), ingredient_id=obj.ingredient_id,
                    ingredient_name=obj.ingredient.display_name, storage_location=obj.item.storage_location,
                    expiration_date=obj.expiration_date, expiration_type=obj.expiration_type,
                    expiration_date_source=obj.expiration_date_source, reminder_type=obj.reminder_type,
                    title=TITLES[obj.reminder_type][lang == "en"], days_before=obj.days_before,
                    created_at=obj.created_at, read_at=obj.read_at, is_read=obj.read_at is not None)
        return data


def inbox(request, params):
    rows = filtered_inbox(request.user, request_preferences(request), today_for(request), params)
    return rows.select_related("item__ingredient").prefetch_related(
        Prefetch("ingredient", queryset=named_foods(request)))


class Inbox(generics.ListAPIView):
    pagination_class = InventoryPages
    serializer_class = InboxOutput

    def get_queryset(self):
        return inbox(self.request, query(self.request, InboxFilters))


class ReadInput(StrictFields):
    is_read = serializers.BooleanField()


class ReadState(APIView):
    @transaction.atomic
    def patch(self, request, pk):
        data = ReadInput(data=request.data)
        data.is_valid(raise_exception=True)
        row = get_object_or_404(inbox(request, {}).select_for_update(of=("self",)), pk=pk)
        desired = data.validated_data["is_read"]
        if desired != (row.read_at is not None):
            row.read_at = timezone.now() if desired else None
            row.save(update_fields=["read_at"])
        return Response(InboxOutput(row, context={"request": request}).data)


for view in (Expiring, ExpirationSummary, Preferences, Inbox, ReadState):
    method_decorator(never_cache, name="dispatch")(view)
