"""Explicit cooking stock confirmations. Preview tokens are stateless and never reserve a lot."""
import hashlib
import json

from django.core import signing
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework import serializers as s
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.localization import language
from inventory.models import InventoryItem
from inventory.serializers import StrictFields

from .availability_views import prepared
from .cooking_plan import preview
from .cooking_stock import apply, locked_lots, reverse as reverse_stock
from .models import CookingEvent, CookingReceipt, CookingStock, RecipeIngredient
from .personal import Conflict, EventInput, EventOutput, lock_cooking_owner, recipe_snapshot, visible
from .scaling import SYSTEMS

SALT = "recipes.cooking-stock.v1"


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str, separators=(",", ":")).encode()).hexdigest()


def primitive(data):
    return json.loads(JSONRenderer().render(data))


class Usage(StrictFields):
    ingredient_id = s.IntegerField(min_value=1, max_value=2**63 - 1)
    quantity = s.DecimalField(max_digits=14, decimal_places=6, min_value=0, required=False)
    unit = s.ChoiceField(choices=RecipeIngredient.Unit, required=False)
    unit_system = s.ChoiceField(choices=list(SYSTEMS), required=False)
    lot_ids = s.ListField(child=s.UUIDField(), min_length=1, max_length=100, required=False)
    skip = s.BooleanField(default=False)

    def validate(self, data):
        ids = data.get("lot_ids", [])
        if len(ids) != len(set(ids)):
            raise s.ValidationError("Duplicate lot.")
        if data["skip"] and data.keys() - {"skip", "ingredient_id"}:
            raise s.ValidationError("A skipped ingredient cannot also have a quantity or lots.")
        if "quantity" not in data and ("unit" in data or "unit_system" in data):
            raise s.ValidationError("Specify a quantity for the actual unit.")
        return data


class Selection(StrictFields):
    servings = s.IntegerField(min_value=1, max_value=20, required=False)
    unit_system = s.ChoiceField(choices=list(SYSTEMS), default="us")
    include_optional = s.BooleanField(default=False)
    optional_positions = s.ListField(child=s.IntegerField(min_value=1, max_value=65535), max_length=100, default=list)
    usage = Usage(many=True, max_length=100, default=list)
    confirm = s.BooleanField(default=False)
    preview_token = s.CharField(max_length=512, required=False)

    def validate(self, data):
        positions = data["optional_positions"]
        if len(set(positions)) != len(positions) or (data["include_optional"] and positions):
            raise s.ValidationError("Choose optional positions or include all.")
        return data


def require_confirmation(body, lang):
    if body.get("confirm") is not True:
        raise s.ValidationError({"confirm": "Açık onay gerekiyor." if lang == "tr" else "Explicit confirmation required."})


def validate_token(token, fingerprint, lang):
    try:
        if signing.loads(token, salt=SALT, max_age=900) == fingerprint:
            return
    except signing.BadSignature:
        pass
    raise Conflict("Önizleme değişti veya süresi doldu. Yeniden önizleyin." if lang == "tr" else
                   "Preview changed or expired. Request a new preview.")


@method_decorator(never_cache, name="dispatch")
class CookingStockView(APIView):
    confirm = existing = reverse = False

    def post(self, request, pk):
        if not isinstance(request.data, dict):
            raise s.ValidationError("Expected a JSON object.")
        lang = language(request)
        if not (self.confirm or self.reverse):
            return self.prepare(request, pk, lang)
        require_confirmation(request.data, lang)
        key = request.headers.get("Idempotency-Key", "").strip()
        if not key or len(key) > 128:
            raise s.ValidationError("Supply Idempotency-Key (1–128 characters).")
        user = request.user
        fingerprint = digest([request.path, request.data])
        with transaction.atomic():
            lock_cooking_owner(user)
            receipt = CookingReceipt.objects.filter(user=user, key=key).first()
            if receipt:
                if receipt.fingerprint != fingerprint:
                    raise Conflict()
                return Response(receipt.result, status=receipt.status_code)
            if CookingEvent.objects.filter(user=user, request_key=key).exists():
                raise Conflict()
            if self.reverse:
                if set(request.data) != {"confirm"}:
                    raise s.ValidationError("Submit only confirm=true.")
                response = Response(reverse_stock(request, pk, lang))
            else:
                response = self.prepare(request, pk, lang)
            CookingReceipt.objects.create(user=user, key=key, fingerprint=fingerprint,
                                          result=primitive(response.data), status_code=response.status_code)
            return response

    def prepare(self, request, pk, lang):
        user = request.user
        event = None
        event_fields = set(EventInput.Meta.fields) - {"servings"} if not self.existing else set()
        payload = {k: v for k, v in request.data.items() if k not in event_fields}
        schema = Selection(data=payload)
        schema.is_valid(raise_exception=True)
        values = schema.validated_data
        token = values.pop("preview_token", None)
        if values.pop("confirm") != self.confirm or bool(token) != self.confirm:
            raise s.ValidationError("Preview first, then send confirm=true with preview_token.")
        rows = visible(user)
        if self.existing:
            events = CookingEvent.objects.filter(user=user)
            if self.confirm:
                events = events.select_for_update()
            event = get_object_or_404(events, pk=pk)
            if CookingStock.objects.filter(event_uuid=pk).exists():
                raise Conflict("Bu kayıt için stok işlemi zaten yapıldı." if lang == "tr" else "Stock already applied.")
            if values.get("servings", event.servings) != event.servings:
                raise s.ValidationError("Use the saved event's serving count.")
        if self.confirm:
            rows = rows.select_for_update(of=("self",))
        recipe = get_object_or_404(prepared(rows), pk=event.recipe_id if event else pk)
        locked = {}
        if self.confirm:
            ids = {line.ingredient_id for line in recipe.ingredients.all()}
            lot_ids = InventoryItem.objects.filter(user=user, ingredient_id__in=ids).values_list("pk", flat=True)
            locked = locked_lots(user, lot_ids)
        try:
            report = primitive(preview(request, recipe, event, values, lang))
        except s.ValidationError:
            if self.confirm:
                raise Conflict("Yeniden önizleyin." if lang == "tr" else "Preview again.") from None
            raise
        fields = {k: request.data[k] for k in event_fields if k in request.data}
        if not event:
            serializer = EventInput(data=dict(fields, servings=report["servings"]))
            serializer.is_valid(raise_exception=True)
            fields = serializer.validated_data
        signature = digest([str(user.pk), values, fields, report])
        if not self.confirm:
            return Response(dict(preview_token=signing.dumps(signature, salt=SALT), **report))
        validate_token(token, signature, lang)
        if not report["usage_plan"]:
            raise s.ValidationError("Uygun stok yok. Yalnız geçmişe kaydedin." if lang == "tr" else
                                    "No eligible stock. Use history-only cooking.")
        if any(row["lot_id"] not in locked for row in report["usage_plan"]):
            raise Conflict("Inventory changed. Preview again.")
        if not event:
            fields.setdefault("cooked_at", timezone.now())
            event = CookingEvent.objects.create(user=user, recipe=recipe, snapshot=recipe_snapshot(recipe),
                                                fingerprint=signature, **fields)
        event.stock_update = apply(event, report, locked)
        return Response(EventOutput(event, context={"lang": lang}).data, status=200 if self.existing else 201)
