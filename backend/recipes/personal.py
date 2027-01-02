import hashlib
import json
from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Avg, Count, Exists, Max, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import generics, serializers
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.localization import language
from .models import CookingEvent, CookingReceipt, Recipe, RecipeInteraction
from .serializers import StrictInput, Summary


class Pages(PageNumberPagination):
    page_size = 10


def accessible(user):
    return Recipe.objects.filter(Q(is_system=True) | Q(creator=user), is_active=True)


def visible(user):
    mine = RecipeInteraction.objects.filter(user=user, recipe_id=OuterRef("pk"))
    stars = RecipeInteraction.objects.filter(recipe_id=OuterRef("pk"), rating__isnull=False).values("recipe")
    events = CookingEvent.objects.filter(user=user, recipe_id=OuterRef("pk")).order_by().values("recipe")
    return accessible(user).annotate(
        favorite_added_at=Subquery(mine.values("favorited_at")),
        is_favorite=Exists(mine.filter(favorited_at__isnull=False)),
        my_rating=Subquery(mine.values("rating")),
        recommendation_preference=Coalesce(Subquery(mine.values("recommendation_preference")), Value("normal")),
        average_rating=Subquery(stars.annotate(mean=Avg("rating")).values("mean")),
        rating_count=Coalesce(Subquery(stars.annotate(n=Count("*")).values("n")), 0),
        times_cooked=Coalesce(Subquery(events.annotate(n=Count("*")).values("n")), 0),
        last_cooked_at=Subquery(events.annotate(latest=Max("cooked_at")).values("latest")),
    )


class FavoriteSummary(Summary):
    added_at = serializers.DateTimeField(source="favorite_added_at", read_only=True)

    class Meta(Summary.Meta):
        fields = Summary.Meta.fields + ("added_at",)


class Favorites(generics.ListAPIView):
    pagination_class = Pages
    serializer_class = FavoriteSummary

    def get_queryset(self):
        return visible(self.request.user).filter(is_favorite=True).prefetch_related("equipment").order_by(
            "-favorite_added_at", "pk"
        )

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "lang": language(self.request)}


class Stars(serializers.IntegerField):
    def to_internal_value(self, data):
        if type(data) is not int:
            raise ValidationError("Use an integer from 1 to 5.")
        return super().to_internal_value(data)


class Activity(APIView):
    action = None

    def result(self, row):
        if self.action == "note":
            if not row.note:
                return Response(status=404)
            return Response(dict(note=row.note, created_at=row.note_created_at, updated_at=row.note_updated_at))
        if self.action == "favorite":
            return Response(dict(is_favorite=bool(row.favorited_at), added_at=row.favorited_at))
        if self.action == "rating":
            return Response({"my_rating": row.rating})
        return Response({"recommendation_preference": row.recommendation_preference})

    def get(self, request, pk):
        recipe = get_object_or_404(accessible(request.user), pk=pk)
        row = RecipeInteraction.objects.filter(user=request.user, recipe=recipe).first()
        return self.result(row or RecipeInteraction())

    @transaction.atomic
    def put(self, request, pk):
        recipe = get_object_or_404(accessible(request.user).select_for_update(), pk=pk)
        fields = {
            "favorite": {},
            "note": {"note": serializers.CharField(max_length=2000)},
            "rating": {"rating": Stars(min_value=1, max_value=5)},
            "preference": {"recommendation_preference": serializers.ChoiceField(RecipeInteraction.Preference.choices)},
        }[self.action]
        if not isinstance(request.data, dict) or set(request.data) != set(fields):
            raise ValidationError({"detail": f"Expected fields: {sorted(fields)}"})
        row, _ = RecipeInteraction.objects.get_or_create(user=request.user, recipe=recipe)
        for key, field in fields.items():
            try:
                setattr(row, key, field.run_validation(request.data[key]))
            except ValidationError as exc:
                raise ValidationError({key: exc.detail}) from exc
        now = timezone.now()
        if self.action == "favorite" and not row.favorited_at:
            row.favorited_at = now
        if self.action == "note":
            row.note_created_at = row.note_created_at or now
            row.note_updated_at = now
        row.save()
        return self.result(row)

    @transaction.atomic
    def delete(self, request, pk):
        recipe = get_object_or_404(accessible(request.user).select_for_update(), pk=pk)
        resets = {
            "favorite": dict(favorited_at=None), "rating": dict(rating=None),
            "preference": dict(recommendation_preference="normal"),
            "note": dict(note="", note_created_at=None, note_updated_at=None),
        }
        RecipeInteraction.objects.filter(user=request.user, recipe=recipe).update(**resets[self.action])
        return Response(status=204)


class EventInput(StrictInput):
    cooked_at = serializers.DateTimeField(required=False)

    class Meta:
        model = CookingEvent
        fields = ("cooked_at", "servings", "actual_minutes", "note", "meal_type")

    def validate_cooked_at(self, value):
        if value > timezone.now():
            raise ValidationError("Cooking time must not be in the future.")
        return value


class EventOutput(serializers.ModelSerializer):
    class Meta:
        model = CookingEvent
        fields = ("id", "recipe_id", "snapshot", *EventInput.Meta.fields)

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["name"] = instance.snapshot["name_" + self.context["lang"]]
        operation = getattr(instance, "stock_update", None)
        data["stock_update_status"] = operation.status if operation else "not_applied"
        data["stock_update"] = operation.history() if operation else None
        return data


class Conflict(APIException):
    status_code = 409
    default_detail = "Idempotency key already used with another payload."


class History(generics.ListAPIView):
    pagination_class = Pages
    serializer_class = EventOutput

    def get_queryset(self):
        return CookingEvent.objects.filter(user=self.request.user).select_related("stock_update")

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "lang": language(self.request)}


def lock_cooking_owner(user):
    # Serialize retries without blocking the FK checks of a concurrent lot writer.
    get_user_model().objects.select_for_update(no_key=True).get(pk=user.pk)


def recipe_snapshot(recipe):
    return {field: getattr(recipe, field) for field in (
        "name_tr", "name_en", "default_servings", "prep_minutes", "cook_minutes", "difficulty", "is_system"
    )}


class Cook(History):
    http_method_names = ["post", "options"]

    @transaction.atomic
    def post(self, request, pk):
        key = request.headers.get("Idempotency-Key")
        if key is not None:
            if not key.strip() or len(key) > 128:
                raise ValidationError({"detail": "Invalid Idempotency-Key."})
            lock_cooking_owner(request.user)
            if CookingReceipt.objects.filter(user=request.user, key=key).exists():
                raise Conflict()
        recipe = get_object_or_404(accessible(request.user).select_for_update(), pk=pk)
        serializer = EventInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        digest = hashlib.sha256(json.dumps([str(pk), values], sort_keys=True, default=str).encode()).hexdigest()
        if key:
            previous = self.get_queryset().filter(request_key=key).first()
            if previous:
                if previous.fingerprint != digest:
                    raise Conflict()
                return Response(self.get_serializer(previous).data)
        snapshot = recipe_snapshot(recipe)
        values.setdefault("cooked_at", timezone.now())
        event = CookingEvent.objects.create(user=request.user, recipe=recipe, snapshot=snapshot,
                                            request_key=key, fingerprint=digest, **values)
        return Response(self.get_serializer(event).data, status=201)


class HistoryItem(History):
    http_method_names = ["get", "patch", "delete", "head", "options"]

    def get_object(self):
        rows = self.get_queryset()
        if self.request.method in ("PATCH", "DELETE"):
            rows = rows.select_for_update(of=("self",))
        return get_object_or_404(rows, pk=self.kwargs["pk"])

    def get(self, request, pk):
        return Response(self.get_serializer(self.get_object()).data)

    @transaction.atomic
    def patch(self, request, pk):
        serializer = EventInput(self.get_object(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        return Response(self.get_serializer(serializer.save()).data)

    @transaction.atomic
    def delete(self, request, pk):
        self.get_object().delete()
        return Response(status=204)


class Statistics(APIView):
    def get(self, request):
        today = timezone.localdate()

        def midnight(days):
            return timezone.make_aware(datetime.combine(today - timedelta(days=days - 1), time.min))

        events = CookingEvent.objects.filter(user=request.user)
        result = events.aggregate(
            total_cooked=Count("*"), unique_recipes=Count("recipe", distinct=True),
            last_7_days=Count("pk", filter=Q(cooked_at__gte=midnight(7))),
            last_30_days=Count("pk", filter=Q(cooked_at__gte=midnight(30))),
        )
        personal = RecipeInteraction.objects.filter(user=request.user, recipe__is_active=True)
        result.update(personal.aggregate(total_favorites=Count("favorited_at"), total_ratings=Count("rating")))
        rows = visible(request.user).prefetch_related("equipment")
        context = {"lang": language(request)}
        frequent = rows.filter(times_cooked__gt=0).order_by("-times_cooked", "-last_cooked_at", "pk")
        best = rows.filter(my_rating__isnull=False).order_by("-my_rating", "pk")
        result["most_cooked"] = Summary(frequent[:5], many=True, context=context).data
        result["highest_rated"] = Summary(best[:5], many=True, context=context).data
        result["recent"] = EventOutput(events.select_related("stock_update")[:5], many=True, context=context).data
        return Response(result)
