import hashlib
import json

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import generics
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.localization import language
from ingredients.models import Ingredient
from ingredients.search import localized, ranked

from .models import BulkReceipt, InventoryItem, StorageLocation
from .serializers import BulkInput, ItemInput, ItemOutput, ListParams, check_ingredients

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
    foods = named_foods(request)
    return rows.prefetch_related(Prefetch("ingredient", queryset=foods))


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
        if "storage_location" in filters:
            rows = rows.filter(storage_location=filters["storage_location"])
        if "category" in filters:
            rows = rows.filter(ingredient__category__slug=filters["category"])
        if "quantity_known" in filters:
            rows = rows.filter(quantity__isnull=not filters["quantity_known"])

        term = filters.get("search")
        order = filters.get("ordering", "-added_at")
        if term or order.lstrip("-") == "name":
            if term:
                foods = ranked(Ingredient.objects.all(), term, translated=False)
                rows = rows.filter(ingredient_id__in=foods.order_by().values("pk"))
            if order.lstrip("-") == "name":
                names = named_foods(self.request).filter(pk=OuterRef("ingredient_id")).order_by()
                rows = rows.annotate(name=Subquery(names.values("display_name")[:1]))
        return hydrated(rows.order_by(order, "id"), self.request)

    @transaction.atomic
    def post(self, request):
        serializer = ItemInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        check_ingredients([serializer.validated_data])
        item = InventoryItem.objects.create(user=request.user, **serializer.validated_data)
        return Response(ItemOutput(hydrated(owned(request), request).get(pk=item.pk)).data, status=201)


@method_decorator(never_cache, name="dispatch")
class InventoryDetail(APIView):
    def get(self, request, pk):
        item = get_object_or_404(hydrated(owned(request), request), pk=pk)
        return Response(ItemOutput(item).data)

    @transaction.atomic
    def patch(self, request, pk):
        item = get_object_or_404(owned(request).select_for_update(), pk=pk)
        serializer = ItemInput(item, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        if "ingredient_id" in changes or "unit" in changes:
            check_ingredients([changes], current=item)
        for name, value in changes.items():
            setattr(item, name, value)
        item.save()
        return Response(ItemOutput(hydrated(owned(request), request).get(pk=pk)).data)

    @transaction.atomic
    def delete(self, request, pk):
        item = get_object_or_404(owned(request).select_for_update(), pk=pk)
        item.delete()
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
        key = request.headers.get("Idempotency-Key", "")
        if not key.strip() or len(key) > 128:
            raise ValidationError({"detail": "Idempotency-Key is required (1–128 characters)."})
        serializer = BulkInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        items = serializer.validated_data["items"]
        payload = json.dumps(items, sort_keys=True, default=str, separators=(",", ":"))
        digest = hashlib.sha256(payload.encode()).hexdigest()

        # Serialize reservation and lookup per owner, including the first request for a key.
        get_user_model().objects.select_for_update(no_key=True).get(pk=request.user.pk)
        receipt = BulkReceipt.objects.filter(user=request.user, key=key).first()
        if receipt:
            if receipt.fingerprint != digest:
                raise Conflict()
            ids = receipt.item_ids
        else:
            check_ingredients(items)
            rows = InventoryItem.objects.bulk_create([InventoryItem(user=request.user, **data) for data in items])
            ids = [row.pk for row in rows]
            BulkReceipt.objects.create(user=request.user, key=key, fingerprint=digest, item_ids=ids)

        existing = owned(request).filter(pk__in=ids).select_for_update().order_by("pk")
        lookup = {item.pk: item for item in hydrated(existing, request)}
        if len(lookup) != len(ids):
            raise Conflict()
        result = ItemOutput([lookup[pk] for pk in ids], many=True)
        return Response({"items": result.data}, status=200 if receipt else 201)
