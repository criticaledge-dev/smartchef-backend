from django.db import transaction
from django.views.decorators.cache import never_cache
from django.utils.decorators import method_decorator
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from ingredients.localization import language
from .models import Recipe, RecipeIngredient
from .serializers import Detail, RecipeInput, Summary


from .personal import accessible, visible
from profiles.models import UserProfile
from .scaling import SYSTEMS, scale_recipe
from .nutrition import personalize, recipe_nutrition
from nutrition.plan_views import requested_date
from profiles.models import MealType


class ScaleRecipe(generics.GenericAPIView):
    def inputs(self, request, pk):
        params = request.query_params
        if any(len(params.getlist(k)) != 1 for k in ("servings", "unit_system", "language", "lang") if k in params):
            raise serializers.ValidationError({"detail": "Duplicate parameter."})
        servings = params.get("servings")
        if servings is not None:
            if not servings.isascii() or not servings.isdigit() or len(servings) > 2 or not 1 <= int(servings) <= 20:
                raise serializers.ValidationError({"servings": "Use an integer from 1 to 20."})
            servings = int(servings)
        system = params.get("unit_system", "us")
        if system not in SYSTEMS:
            raise serializers.ValidationError({"unit_system": list(SYSTEMS)})
        lang = params.get("language", params.get("lang", language(request))).lower().replace("_", "-").split("-")[0]
        if lang not in ("tr", "en"):
            raise serializers.ValidationError({"language": "Use tr or en."})
        lines = RecipeIngredient.objects.select_related("ingredient__nutrition").prefetch_related(
            "ingredient__translations")
        if getattr(self, "compatibility", False):
            from ingredients.allergens import evidence_rows

            lines = lines.select_related("ingredient__assessment__source").prefetch_related(
                Prefetch("ingredient__allergen_findings", queryset=evidence_rows().queryset))
        recipe = get_object_or_404(accessible(request.user).prefetch_related(
            Prefetch("ingredients", queryset=lines)), pk=pk)
        default = None
        if servings is None:
            default = UserProfile.objects.filter(user=request.user).values_list("default_servings", flat=True).first()
        return recipe, servings, default, system, lang

    def get(self, request, pk):
        recipe, servings, default, system, lang = self.inputs(request, pk)
        return Response(scale_recipe(recipe, servings, profile_servings=default, unit_system=system, lang=lang))


def optional_selection(params):
    flag = params.get("include_optional", "false")
    if flag not in ("true", "false"):
        raise serializers.ValidationError({"include_optional": "Use true or false."})
    positions = []
    if "optional_positions" in params:
        raw = params["optional_positions"].split(",")
        if len(raw) > 100 or any(not s.isascii() or not s.isdigit() or len(s) > 5 for s in raw):
            raise serializers.ValidationError({"optional_positions": "Use comma-separated positions."})
        positions = list(map(int, raw))
        if len(set(positions)) != len(positions):
            raise serializers.ValidationError({"optional_positions": "Duplicate position."})
    return flag == "true", positions


@method_decorator(never_cache, name="dispatch")
class RecipeNutrition(ScaleRecipe):
    compatibility = False

    def get(self, request, pk):
        params = request.query_params
        allowed = {"servings", "include_optional", "optional_positions", "unit_system", "language",
                   "lang", "meal_type", "date", "format"}
        if set(params) - allowed or any(len(params.getlist(k)) != 1 for k in params):
            raise serializers.ValidationError({"detail": "Unknown or repeated parameter."})
        day = requested_date(params)
        meal = params.get("meal_type")
        if meal is not None and meal not in MealType.values:
            raise serializers.ValidationError({"meal_type": MealType.values})
        include_all, positions = optional_selection(params)
        recipe, servings, default, system, lang = self.inputs(request, pk)
        if self.compatibility:
            from .compatibility import evaluate

            try:
                return Response(evaluate(recipe, request.user, include_optional=include_all,
                                         optional_positions=positions, lang=lang, servings=servings or default,
                                         unit_system=system, day=day, meal_type=meal))
            except ValueError as error:
                raise serializers.ValidationError({"detail": str(error)}) from None
        try:
            result = recipe_nutrition(recipe, servings or default or recipe.default_servings,
                                      include_optional=include_all, optional_positions=positions,
                                      unit_system=system, lang=lang)
        except ValueError as error:
            raise serializers.ValidationError({"detail": str(error)}) from None
        result["servings_source"] = "request" if servings else "profile" if default else "recipe"
        personalize(result, request.user, day, meal)
        return Response(result)


def detail(user, pk, lang):
    rows = visible(user).prefetch_related(
        "equipment", "steps__ingredients",
        Prefetch("ingredients", queryset=RecipeIngredient.objects.select_related("ingredient")
                 .prefetch_related("ingredient__translations")),
    )
    return Detail(get_object_or_404(rows, pk=pk), context={"lang": lang}).data


class RecipePagination(PageNumberPagination):
    page_size = 10


class RecipeList(generics.ListAPIView):
    pagination_class = RecipePagination
    serializer_class = Summary
    mine = False

    def get_queryset(self):
        rows = visible(self.request.user).prefetch_related("equipment")
        if self.mine:
            rows = rows.filter(creator=self.request.user)
        query = self.request.query_params.get("search", "").strip()
        if query:
            rows = rows.filter(Q(name_en__icontains=query) | Q(name_tr__icontains=query))
        return rows.order_by("name_" + language(self.request), "id")

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "lang": language(self.request)}


class RecipeCollection(RecipeList):
    @transaction.atomic
    def post(self, request):
        serializer = RecipeInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        recipe = serializer.save(creator=request.user)
        return Response(detail(request.user, recipe.pk, language(request)), status=201)


class RecipeDetail(generics.GenericAPIView):
    serializer_class = RecipeInput

    def get(self, request, pk):
        return Response(detail(request.user, pk, language(request)))

    def editable(self, user, pk):
        recipe = get_object_or_404(visible(user).select_for_update(), pk=pk)
        if recipe.is_system:
            raise PermissionDenied("System recipes are read-only.")
        return recipe

    @transaction.atomic
    def patch(self, request, pk):
        recipe = self.editable(request.user, pk)
        serializer = self.get_serializer(recipe, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(detail(request.user, pk, language(request)))

    @transaction.atomic
    def delete(self, request, pk):
        recipe = self.editable(request.user, pk)
        recipe.is_active = False
        recipe.save(update_fields=["is_active", "updated_at"])
        return Response(status=204)
