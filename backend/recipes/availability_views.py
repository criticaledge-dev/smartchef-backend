"""Per-request inventory snapshot and read-only recipe availability endpoints."""
import re
from decimal import Decimal

from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.allergens import evidence_rows
from ingredients.localization import language
from ingredients.models import Ingredient
from inventory.availability import availability, inventory_index
from inventory.expiration import today_for
from profiles.models import KitchenPreferences, UserProfile

from .compatibility import OK, SearchPolicy, evaluate
from .discovery import NUMBERS, NUTRIENTS, candidates, nutrient_match, parse
from .models import RecipeIngredient
from .nutrition import recipe_nutrition
from .personal import visible
from .scaling import SYSTEMS
from .views import RecipePagination, optional_selection

METRICS = {"ingredient_coverage_percentage", "presence_percentage", "max_servings",
           "missing_ingredient_count", "sufficient_ingredient_count"}
COMMON = {"servings", "unit_system", "lang", "language", "format", "include_optional"}


def parameters(query, detail):
    if any(len(query.getlist(k)) != 1 for k in query):
        raise ValidationError("Duplicate parameter.")
    if "ordering" in query and not re.fullmatch(r"-?[a-z_]+", query["ordering"]):
        raise ValidationError({"ordering": "Invalid ordering."})
    if detail and set(query) - COMMON - {"optional_positions"}:
        raise ValidationError("Invalid detail parameter.")
    params = query.copy()
    options = {}
    for key, maximum in (("servings", 20), ("min_match_percentage", 100), ("max_missing_ingredients", 100)):
        if key in params:
            value = params.pop(key)[0]
            if not re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]{1,6})?" if key == "min_match_percentage" else
                                r"[0-9]{1,3}", value):
                raise ValidationError({key: "Invalid number."})
            value = Decimal(value) if key == "min_match_percentage" else int(value)
            if not int(key == "servings") <= value <= maximum:
                raise ValidationError({key: "Out of range."})
            options[key] = value
    system = params.pop("unit_system", ["us"])[0]
    if system not in SYSTEMS:
        raise ValidationError({"unit_system": list(SYSTEMS)})
    optional, positions = optional_selection(params)
    if detail:
        params.pop("optional_positions", None)
    full = params.pop("fully_available_only", ["false"])[0]
    if full not in ("true", "false"):
        raise ValidationError({"fully_available_only": "Use true or false."})
    order = params.get("ordering", "-relevance" if params.get("search") else "-ingredient_coverage_percentage")
    if order.removeprefix("-") in METRICS:
        params.pop("ordering", None)
    parsed = parse(params)
    return parsed, options, system, optional, positions, full == "true", order


def kitchen_checks(recipe, kitchen, tools):
    required = {item.pk for item in recipe.equipment.all()}
    known = kitchen and kitchen.equipment_known
    missing = sorted(required - tools) if known else []
    equipment = "unknown" if required and not known else "missing" if missing else "ok"
    exceeded = []
    if kitchen:
        for key, limit in (("prep_minutes", kitchen.max_prep_minutes), ("cook_minutes", kitchen.max_cooking_minutes)):
            if limit is not None and getattr(recipe, key) > limit:
                exceeded.append(key)
    return dict(equipment_status=equipment, missing_equipment=missing,
                time_status="unknown" if not kitchen else "exceeded" if exceeded else "ok",
                exceeded_limits=exceeded)


def prepared(rows):
    foods = Ingredient.objects.select_related("nutrition", "assessment__source").prefetch_related(
        "translations", evidence_rows())
    lines = RecipeIngredient.objects.prefetch_related(Prefetch("ingredient", queryset=foods))
    return rows.order_by("pk").prefetch_related("equipment", Prefetch("ingredients", queryset=lines))


def assess(recipe, user, index, policy, kitchen, tools, default, lang, options, selection):
    report = availability(recipe, index, options.get("servings"), default, **selection)
    nutrition = recipe_nutrition(recipe, report["servings"], **selection)
    check = evaluate(recipe, user, nutrition=nutrition, policy=policy, **selection)
    kitchen_result = kitchen_checks(recipe, kitchen, tools)
    allowed = (check["overall_status"] == OK and recipe.recommendation_preference != "never"
               and kitchen_result["equipment_status"] == "ok" and kitchen_result["time_status"] == "ok")
    report.update(compatible=allowed, included_positions=check["included_positions"],
                  dietary_checks_complete=check["overall_status"] == OK,
                  compatibility_status=check["overall_status"], restriction_reasons=check["reasons"],
                  recommendation_preference=recipe.recommendation_preference, **kitchen_result,
                  checks={rule: [reason for reason in check["reasons"] if reason["rule"] == rule]
                          for rule in ("allergy", "intolerance", "diet", "excluded", "religion", "special")},
                  eligible_for_auto_recommendation=allowed and report["date_eligible"]["availability_status"] == "available")
    return report, nutrition["per_serving_nutrition"]


@method_decorator(never_cache, name="dispatch")
class AvailabilityView(APIView):
    def get(self, request, pk=None):
        user = request.user
        params, options, system, optional, positions, full, order = parameters(request.query_params, pk is not None)
        lang = params.get("language", params.get("lang", language(request)))
        selection = dict(include_optional=optional, optional_positions=positions, unit_system=system, lang=lang)
        rows = visible(user)
        if pk is not None:
            recipes = [get_object_or_404(prepared(rows), pk=pk)]
        else:
            rows = candidates(rows, user, params)
            recipes = list(prepared(rows))
        ids = {line.ingredient_id for recipe in recipes for line in recipe.ingredients.all()}
        index = inventory_index(user, ids, today_for(request), lang)
        default = UserProfile.objects.filter(user=user).values_list("default_servings", flat=True).first()
        kitchen = KitchenPreferences.objects.filter(user=user).prefetch_related("available_equipment").first()
        tools = {item.pk for item in kitchen.available_equipment.all()} if kitchen else set()
        policy = SearchPolicy(user, {**params, "use_profile_preferences": True})
        bounds = {k: params[k] for k in NUMBERS if k in params}
        screen = params.get("compatible_only") or params.get("use_profile_preferences") or any(
            k in params for k in ("diet_type", "exclude_allergens", "special_diets"))
        key = order.removeprefix("-")
        matches, missing = [], []
        for recipe in recipes:
            if pk is None and not any(optional or not line.optional for line in recipe.ingredients.all()):
                continue
            try:
                report, values = assess(recipe, user, index, policy, kitchen, tools, default, lang, options, selection)
            except ValueError as error:
                raise ValidationError({"detail": str(error)}) from None
            if pk is not None:
                return Response(report)
            if full and report["availability_status"] != "available":
                continue
            if screen and not report["compatible"]:
                continue
            if Decimal(report["ingredient_coverage_percentage"]) < options.get("min_match_percentage", 0):
                continue
            if "max_missing_ingredients" in options and report["missing_ingredient_count"] > options["max_missing_ingredients"]:
                continue
            if not nutrient_match(values, bounds):
                continue
            if key in METRICS:
                value = Decimal(report[key])
            elif key in NUTRIENTS:
                raw = values.get(NUTRIENTS[key])
                value = Decimal(raw) if raw is not None else None
            elif key == "relevance":
                value = getattr(recipe, key, 0)
            else:
                value = getattr(recipe, "name_" + lang if key == "name" else key)
            if value is None:
                missing.append(report)
            else:
                matches.append((value, report))
        matches.sort(key=lambda pair: pair[0], reverse=order.startswith("-"))
        pages = RecipePagination()
        page = pages.paginate_queryset([row for _, row in matches] + missing, request)
        return pages.get_paginated_response(page)
