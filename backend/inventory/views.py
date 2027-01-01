import hashlib
import json
from functools import wraps

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.localization import language
from ingredients.models import Ingredient
from ingredients.search import localized, ranked

from . import stock
from .expiration import status_filter, today_for
from .models import BulkReceipt, InventoryItem, StockMovement, StockThreshold, StorageLocation
from .serializers import (
    BulkInput, ItemInput, ItemOutput, ListParams,
    SummaryParams, HistoryParams, MovementInput, MovementOutput, ThresholdInput, ThresholdOutput,
    check_ingredients,
)
from .summary import summarize


def fingerprint(data):
    payload = json.dumps(data, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def reserve(request, digest, *, required=False):
    key = request.headers.get("Idempotency-Key")
    if key is None and not required:
        return None, None
    if not key or not key.strip() or len(key) > 128:
        raise ValidationError({"detail": "Use an Idempotency-Key of 1–128 characters."})
    get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
    receipt = BulkReceipt.objects.filter(user=request.user, key=key).first()
    if receipt and receipt.fingerprint != digest:
        raise Conflict()
    return key, receipt


def mutation(method):
    @wraps(method)
    @transaction.atomic
    def handle(self, request, *args, **kwargs):
        digest = fingerprint([request.method, request.path, request.data])
        key, receipt = reserve(request, digest)
        if receipt:
            return Response(receipt.response, status=receipt.response_status)
        response = method(self, request, *args, **kwargs)
        if key:
            BulkReceipt.objects.create(user=request.user, key=key, fingerprint=digest, item_ids=[],
                                       response=response.data, response_status=response.status_code)
        return response
    return handle


TURKISH = {
    "refrigerator": "Buzdolabı", "freezer": "Dondurucu", "pantry": "Kiler",
    "countertop": "Mutfak tezgâhı", "other": "Diğer",
}


def owned(request):
    return InventoryItem.objects.filter(user=request.user)


def named_foods(request):
    lang = language(request)
    fields = ["translated", "name"] if lang == "en" else ["translated", "english", "name"]
    return localized(Ingredient.objects.all(), lang).annotate(display_name=Coalesce(*fields))


def hydrated(rows, request):
    names = named_foods(request).filter(pk=OuterRef("ingredient_id")).order_by()
    return rows.select_related("ingredient__category").annotate(
        localized_name=Subquery(names.values("display_name")[:1]))


class InventoryPages(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


@method_decorator(never_cache, name="dispatch")
class InventoryList(generics.ListAPIView):
    serializer_class = ItemOutput
    pagination_class = InventoryPages

    def get_queryset(self):
        params = self.request.query_params
        if any(len(params.getlist(k)) != 1 for k in params):
            raise ValidationError("Do not repeat query parameters.")
        serializer = ListParams(data=params.dict())
        serializer.is_valid(raise_exception=True)
        filters = serializer.validated_data
        rows = owned(self.request)
        if "expiration_status" in filters:
            rows = rows.filter(status_filter(filters["expiration_status"], today_for(self.request)))
        if "expiration_type" in filters:
            rows = rows.filter(expiration_type=filters["expiration_type"])
        if "storage_location" in filters:
            rows = rows.filter(storage_location=filters["storage_location"])
        if "category" in filters:
            rows = rows.filter(ingredient__category__slug=filters["category"])
        if "quantity_known" in filters:
            rows = rows.filter(quantity__isnull=not filters["quantity_known"])

        term = filters.get("search")
        order = filters.get("ordering", "-added_at")
        if term:
            foods = ranked(Ingredient.objects.all(), term, translated=False)
            rows = rows.filter(ingredient_id__in=foods.order_by().values("pk"))
        if order.lstrip("-") == "name":
            order = order.replace("name", "localized_name")
        return hydrated(rows, self.request).order_by(order, "id")

    @mutation
    def post(self, request):
        serializer = ItemInput(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        item, = stock.add_items(request.user, [serializer.validated_data])
        return Response(ItemOutput(hydrated(owned(request), request).get(pk=item.pk), context={"request": request}).data, status=201)


@method_decorator(never_cache, name="dispatch")
class InventoryDetail(APIView):
    def get(self, request, pk):
        item = get_object_or_404(hydrated(owned(request), request), pk=pk)
        return Response(ItemOutput(item, context={"request": request}).data)

    @mutation
    def patch(self, request, pk):
        item = stock.edit_item(request.user, pk, request.data, request=request)
        return Response(ItemOutput(hydrated(owned(request), request).get(pk=item.pk), context={"request": request}).data)

    @mutation
    def delete(self, request, pk):
        stock.remove_item(request.user, pk)
        return Response(status=204)


@method_decorator(never_cache, name="dispatch")
class Summary(APIView):
    def get(self, request):
        counts = owned(request).aggregate(
            total_items=Count("pk"), unique_ingredients=Count("ingredient", distinct=True),
            unknown_quantity_count=Count("pk", filter=Q(quantity=None)),
            **{code: Count("pk", filter=Q(storage_location=code)) for code in StorageLocation.values},
        )
        counts["by_location"] = {code: counts.pop(code) for code in StorageLocation.values}
        return Response(counts)


class Locations(APIView):
    def get(self, request):
        lang = language(request)
        return Response([dict(code=code, name_tr=TURKISH[code], name_en=en,
                              name=TURKISH[code] if lang == "tr" else en)
                         for code, en in StorageLocation.choices])


class Conflict(APIException):
    status_code = 409
    default_detail = "This key was already used with different items or an item has been removed."


class Bulk(APIView):
    @transaction.atomic
    def post(self, request):
        serializer = BulkInput(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data["items"]
        digest = fingerprint(items)
        key, receipt = reserve(request, digest, required=True)
        if receipt:
            ids = receipt.item_ids
        else:
            rows = stock.add_items(request.user, items)
            ids = [row.pk for row in rows]
            # Bulk replays keep the original balances but reflect later note edits (6.1).
            balances = [dict(quantity=str(row.quantity) if row.quantity is not None else None,
                             quantity_known=row.quantity is not None, unit=row.unit, unit_system=row.unit_system)
                        for row in rows]
            BulkReceipt.objects.create(user=request.user, key=key, fingerprint=digest, item_ids=ids,
                                       response={"balances": balances})

        existing = owned(request).filter(pk__in=ids).select_for_update(of=("self",)).order_by("pk")
        lookup = {item.pk: item for item in hydrated(existing, request)}
        if len(lookup) != len(ids):
            raise Conflict()
        result = ItemOutput([lookup[pk] for pk in ids], many=True, context={"request": request}).data
        if receipt and receipt.response:
            for item, original in zip(result, receipt.response["balances"], strict=True):
                item.update(original)
        return Response({"items": result}, status=200 if receipt else 201)


class MovementHistory(generics.ListAPIView):
    pagination_class = InventoryPages
    serializer_class = MovementOutput

    def get_queryset(self):
        query = self.request.query_params
        if any(len(query.getlist(name)) > 1 for name in query):
            raise ValidationError("Duplicate query parameter.")
        filters = HistoryParams(data=query.dict())
        filters.is_valid(raise_exception=True)
        params = filters.validated_data
        records = StockMovement.objects.filter(user=self.request.user)
        if "pk" in self.kwargs:
            records = records.filter(lot_id=self.kwargs["pk"])
            if not records.exists():
                raise NotFound()
        for key in ("ingredient_id", "movement_type"):
            if key in params:
                records = records.filter(**{key: params[key]})
        if "start_date" in params:
            records = records.filter(occurred_at__date__gte=params["start_date"])
        if "end_date" in params:
            records = records.filter(occurred_at__date__lte=params["end_date"])
        return records


class LotMovements(MovementHistory):
    @mutation
    def post(self, request, pk):
        data = MovementInput(data=request.data)
        data.is_valid(raise_exception=True)
        row = stock.record(request.user, pk, data.validated_data)
        return Response(MovementOutput(row).data, status=201)


def thresholds(request):
    return StockThreshold.objects.filter(user=request.user)


class Thresholds(generics.ListAPIView):
    serializer_class = ThresholdOutput
    pagination_class = InventoryPages

    def get_queryset(self):
        return thresholds(self.request).order_by("ingredient_id")


class ThresholdDetail(APIView):
    def get(self, request, ingredient_id):
        if ingredient_id > 2**63 - 1:
            raise NotFound()
        return Response(ThresholdOutput(get_object_or_404(thresholds(request), ingredient_id=ingredient_id)).data)

    @transaction.atomic
    def put(self, request, ingredient_id):
        if ingredient_id > 2**63 - 1:
            raise NotFound()
        data = ThresholdInput(data=request.data)
        data.is_valid(raise_exception=True)
        check_ingredients([dict(ingredient_id=ingredient_id, **data.validated_data)])
        threshold, created = StockThreshold.objects.update_or_create(
            user=request.user, ingredient_id=ingredient_id, defaults=data.validated_data)
        return Response(ThresholdOutput(threshold).data, status=201 if created else 200)

    @transaction.atomic
    def delete(self, request, ingredient_id):
        if ingredient_id > 2**63 - 1:
            raise NotFound()
        threshold = get_object_or_404(thresholds(request).select_for_update(), ingredient_id=ingredient_id)
        threshold.delete()
        return Response(status=204)


class StockSummary(generics.GenericAPIView):
    pagination_class = InventoryPages
    low_only = False

    def get(self, request):
        params = request.query_params
        allowed = {"ingredient_id", "page", "page_size", "format", "lang"}
        if set(params) - allowed or any(len(params.getlist(k)) > 1 for k in params):
            raise ValidationError("Unknown or repeated parameter.")
        data = SummaryParams(data=params.dict())
        data.is_valid(raise_exception=True)
        lots = owned(request)
        limits = thresholds(request)
        foods = named_foods(request).filter(
            Q(pk__in=lots.order_by().values("ingredient_id")) | Q(pk__in=limits.values("ingredient_id")))
        if "ingredient_id" in data.validated_data:
            foods = foods.filter(pk=data.validated_data["ingredient_id"])
        foods = foods.select_related("nutrition").order_by("display_name", "pk").prefetch_related(
            Prefetch("inventoryitem_set", queryset=lots.order_by("id"), to_attr="lots"),
            Prefetch("stockthreshold_set", queryset=limits, to_attr="limits"))
        if self.low_only:
            rows = [result for food in foods if (result := summarize(food))["status"] in ("low_stock", "out_of_stock")]
        else:
            rows = foods
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(page if self.low_only else [summarize(food) for food in page])


for view in (MovementHistory, Thresholds, ThresholdDetail, StockSummary):
    method_decorator(never_cache, name="dispatch")(view)
