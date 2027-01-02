import hashlib
import json
from collections import defaultdict
from decimal import localcontext

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.allergens import localized_food
from ingredients.localization import category_label, language
from recipes.scaling import CALCULATION_PRECISION, number

from . import serializers as inputs
from .models import Receipt, ShoppingItem, ShoppingList
from .services import apply_plan, edit, generate, rows_for, transfer


class Conflict(APIException):
    status_code = 409
    default_detail = "Request is stale or key already used with different input."


class Pages(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


def valid(schema, request, instance=None):
    serializer = schema(instance, data=request.data, partial=request.method == "PATCH")
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def amounts(item):
    required, paid = item.required_quantity, item.purchased_quantity
    return dict(required_quantity=number(required) if required is not None else None,
                purchased_quantity=number(paid) if paid is not None else None,
                transferred_quantity=number(item.transferred_quantity),
                transferable_quantity=number(paid - item.transferred_quantity) if paid is not None else None,
                pending_quantity=number(max(0, required - paid)) if required is not None and paid is not None else None)


def item_data(item, lang):
    food = item.ingredient
    return dict(id=str(item.pk), ingredient_id=food.pk, ingredient_name=localized_food(food, lang),
                category=food.category.slug if food.category else None, category_name=category_label(food.category, lang),
                unit=item.unit, unit_system=item.unit_system, source=item.source, note=item.note,
                checked=item.checked, threshold_id=item.threshold_id, calculation=item.calculation,
                created_at=item.created_at, updated_at=item.updated_at, **amounts(item))


def list_data(row):
    return dict(id=str(row.pk), name=row.name, description=row.description, status=row.status,
                created_at=row.created_at, updated_at=row.updated_at, item_count=row.item_count)


def last_list(user, pk=None):
    rows = ShoppingList.objects.filter(user=user, deleted_at=None).annotate(
        item_count=Count("items", filter=Q(items__removed_at=None)))
    return get_object_or_404(rows, pk=pk) if pk else rows


def parameters(request, fields, orders, default):
    query = request.query_params
    if set(query) - set(fields) - {"lang", "page", "page_size", "ordering", "format"} or any(
            len(query.getlist(k)) != 1 for k in query):
        raise ValidationError("Unknown or duplicate parameter.")
    if query.get("lang", "en") not in ("en", "tr"):
        raise ValidationError("Use tr or en.")
    order = query.get("ordering", default)
    if order not in {*orders, *("-" + key for key in orders)}:
        raise ValidationError({"ordering": sorted(orders)})
    for key, limit in (("page_size", 100), ("page", 10**9)):
        raw = query.get(key, "1")
        if not raw.isascii() or not raw.isdigit() or len(raw) > 10 or not 1 <= int(raw) <= limit:
            raise ValidationError({key: "Invalid page or size."})
    return order


def items_response(request, row, nested):
    order = parameters(request, {"category", "source", "checked", "group_by", "search"},
                       {"created_at", "updated_at", "name", "category", "required_quantity", "checked"}, "category")
    query, lang = request.query_params, language(request)
    rows = rows_for(row)
    if "source" in query:
        if query["source"] not in ShoppingItem.Source.values:
            raise ValidationError("Unknown source.")
        rows = rows.filter(source=query["source"])
    if "checked" in query:
        if query["checked"] not in ("true", "false"):
            raise ValidationError("Expected true or false.")
        rows = rows.filter(checked=query["checked"] == "true")
    if "category" in query:
        rows = rows.filter(ingredient__category__slug=query["category"])
    if "search" in query:
        term = query["search"]
        rows = rows.filter(Q(ingredient__name__icontains=term) |
                           Q(ingredient__translations__display_name__icontains=term)).distinct()
    if query.get("group_by", "category") != "category":
        raise ValidationError("Use group_by=category.")
    pages = Pages()
    if order.lstrip("-") == "name":
        rows = sorted(rows.order_by("pk"), key=lambda r: localized_food(r.ingredient, lang).casefold(),
                      reverse=order.startswith("-"))
    else:
        rows = rows.order_by(order.replace("category", "ingredient__category__slug"), "pk")
    items = [item_data(item, lang) for item in pages.paginate_queryset(rows, request)]
    result = pages.get_paginated_response(items).data
    if "group_by" in query:
        groups = defaultdict(list)
        for item in items:
            groups[item["category"]].append(item)
        result["groups"] = [dict(category=k, category_name=v[0]["category_name"], items=v) for k, v in groups.items()]
    if nested:
        return Response(dict(**list_data(row), items=items, pagination={k: v for k, v in result.items() if k != "results"},
                             selections=row.selections, low_stock=row.low_stock))
    return Response(result)


@method_decorator(never_cache, name="dispatch")
class Shopping(APIView):
    action = "lists"

    def get(self, request, pk=None):
        if pk:
            return items_response(request, last_list(request.user, pk), self.action == "lists")
        rows = last_list(request.user)
        order = parameters(request, {"status", "search"}, {"name", "created_at", "updated_at", "status"}, "-updated_at")
        query = request.query_params
        if "status" in query:
            if query["status"] not in ShoppingList.Status.values:
                raise ValidationError("Invalid status.")
            rows = rows.filter(status=query["status"])
        if query.get("search"):
            rows = rows.filter(name__icontains=query["search"])
        pages = Pages()
        page = pages.paginate_queryset(rows.order_by(order, "pk"), request)
        return pages.get_paginated_response([list_data(row) for row in page])

    @transaction.atomic
    def mutate(self, request, pk=None, item_id=None):
        user = request.user
        key = request.headers.get("Idempotency-Key")
        if not isinstance(request.data, dict):
            raise ValidationError("Expected an object.")
        action = self.action
        if key is not None and (not key.strip() or len(key) > 128):
            raise ValidationError("Invalid Idempotency-Key.")
        if action == "transfer" and not key and valid(inputs.TransferInput, request)["confirm"]:
            raise ValidationError("Confirmed transfers require Idempotency-Key.")
        if key:
            get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)
            fingerprint = digest([request.method, request.path, request.data])
            receipt = Receipt.objects.filter(user=user, key=key).first()
            if receipt:
                if fingerprint != receipt.digest:
                    raise Conflict()
                return Response(receipt.result, status=receipt.status_code)
        with localcontext() as ctx:
            ctx.prec = CALCULATION_PRECISION
            response = self.write(request, pk, item_id)
        if key and not (isinstance(response.data, dict) and response.data.get("preview")):
            Receipt.objects.create(user=user, key=key, digest=fingerprint,
                                   result=json.loads(JSONRenderer().render(response.data)) if response.data else None,
                                   status_code=response.status_code)
        return response

    post = patch = delete = mutate

    def write(self, request, pk, item_id):
        user, lang = request.user, language(request)
        if not pk:
            row = ShoppingList.objects.create(user=user, **valid(inputs.ListInput, request))
            return Response(list_data(last_list(user, row.pk)), status=201)
        row = get_object_or_404(ShoppingList.objects.select_for_update(), pk=pk, user=user, deleted_at=None)
        if self.action == "lists":
            if request.method == "DELETE":
                row.deleted_at = timezone.now()
                row.save()
                return Response(status=204)
            changes = valid(inputs.ListInput, request, row)
            for field, value in changes.items():
                setattr(row, field, value)
            row.save()
            return Response(list_data(last_list(user, pk)))
        if row.status == "archived" or (row.status != "active" and self.action != "transfer"):
            raise Conflict("Reopen the list first.")
        if self.action == "items":
            item = get_object_or_404(rows_for(row), pk=item_id) if item_id else None
            if request.method == "DELETE":
                item.removed_at = timezone.now()
                item.save()
                row.save()
                return Response(status=204)
            data = valid(inputs.ItemInput, request, item)
            item = edit(row, data, item)
            row.save()
            return Response(item_data(rows_for(row).get(pk=item.pk), lang), status=200 if item_id else 201)
        schema = {"recipes": inputs.Recipes, "low": inputs.LowStock, "transfer": inputs.TransferInput}[self.action]
        data = valid(schema, request)
        if self.action == "transfer":
            token = digest([row.pk, row.updated_at, data["items"]])
            if data.get("preview_token", token) != token:
                raise Conflict()
            result = transfer(request, row, data)
            result["preview_token"] = token
        else:
            result = generate(request, row, data, lang)
            token = digest([row.pk, row.updated_at, result])
            if data.get("preview_token", token) != token:
                raise Conflict()
            if data["confirm"]:
                apply_plan(row, result)
            result["preview_token"] = token
        if data["confirm"]:
            row.save()
        return Response(dict(preview=not data["confirm"], **result))
