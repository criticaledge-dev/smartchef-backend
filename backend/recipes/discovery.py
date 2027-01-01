"""Validated search parameters, localized facets and PostgreSQL relevance."""
import re
from decimal import Decimal

from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import Case, Exists, F, FloatField, Func, OuterRef, Prefetch, Q, TextField, Value, When
from django.db.models.functions import Greatest
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView

from ingredients.allergens import evidence_rows
from ingredients.localization import language, normalize
from ingredients.models import Ingredient
from ingredients.search import original, ranked
from profiles.models import Allergy, CookingSkill, Cuisine, DietType, Equipment, KitchenPreferences, MealType, SpecialDiet

from .compatibility import OK, SearchPolicy, evaluate
from .models import RecipeIngredient
from .nutrition import recipe_nutrition
from .personal import visible

NUTRIENTS = {
    "calories": "energy_kcal", "protein": "protein_g", "carbs": "carbohydrate_g", "fat": "fat_g",
    "fiber": "dietary_fiber_g", "sodium": "sodium_mg", "saturated_fat": "saturated_fat_g",
}
ORDERS = ("relevance", "name", "total_minutes", "calories", "protein", "average_rating",
          "rating_count", "times_cooked", "created_at")
FLAGS = set("""is_system include_optional compatible_only use_profile_preferences available_equipment_only
use_profile_time use_profile_skill favorites_only previously_cooked never_cooked exclude_do_not_recommend""".split())
NUMBERS = {"min_" + key for key in list(NUTRIENTS)[:5]} | {"max_" + key for key in NUTRIENTS}
INTEGERS = {"min_prep_minutes", "max_prep_minutes", "min_cook_minutes", "max_cook_minutes",
            "max_total_minutes", "min_rating_count", "min_my_rating"}
LISTS = {"meal_type": MealType.values, "cuisine": Cuisine, "category": None, "tags": None,
         "equipment": Equipment, "difficulty": CookingSkill.values, "exclude_allergens": Allergy,
         "special_diets": SpecialDiet.values, "include_ingredients": Ingredient, "exclude_ingredients": Ingredient}
SINGLE = {"search", "ordering", "lang", "language", "diet_type", "match_mode", "page", "format"}
ALLOWED = FLAGS | NUMBERS | INTEGERS | set(LISTS) | SINGLE | {"min_average_rating"}

TURKISH = dict(zip(
    ("turkish italian mexican japanese chinese korean indian french greek mediterranean middle_eastern american "
     "thai spanish breakfast morning_snack lunch afternoon_snack dinner evening_snack beginner intermediate advanced "
     "omnivore vegetarian vegan pescatarian flexitarian ketogenic mediterranean low_carb high_protein low_fat paleo "
     "gluten_free dairy_free stove oven microwave air_fryer blender food_processor toaster kettle grill pressure_cooker "
     "rice_cooker slow_cooker frying_pan saucepan large_pot baking_tray hand_mixer kitchen_scale refrigerator freezer "
     "relevance name total_minutes calories protein average_rating rating_count times_cooked created_at").split(),
    ("Türk|İtalyan|Meksika|Japon|Çin|Kore|Hint|Fransız|Yunan|Akdeniz|Orta Doğu|Amerikan|Tayland|İspanyol|"
     "Kahvaltı|Kuşluk|Öğle|İkindi|Akşam|Gece ara öğünü|Başlangıç|Orta|İleri|Hepçil|Vejetaryen|Vegan|"
     "Pesketaryen|Fleksitaryen|Ketojenik|Akdeniz|Düşük karbonhidrat|Yüksek protein|Düşük yağ|Paleo|"
     "Glutensiz|Süt ürünsüz|Ocak|Fırın|Mikrodalga|Sıcak hava fritözü|Blender|Mutfak robotu|Ekmek kızartma makinesi|"
     "Su ısıtıcısı|Izgara|Düdüklü tencere|Pilav makinesi|Yavaş pişirici|Tava|Sos tenceresi|Büyük tencere|"
     "Fırın tepsisi|El mikseri|Mutfak tartısı|Buzdolabı|Dondurucu|İlgi düzeyi|Ad|Toplam süre|Kalori|Protein|"
     "Ortalama puan|Puan sayısı|Pişirme sayım|Eklenme tarihi").split("|"), strict=True))


TURKISH.update({
    "side": "Yan yemek", "eggs": "Yumurta", "student": "Öğrenci", "quick": "Hızlı",
    "pilaf": "Pilav", "spread": "Sürmelik", "pasta": "Makarna", "snack": "Ara öğün",
    "porridge": "Lapa", "salad": "Salata", "skillet": "Tava", "stew": "Sulu yemek",
    "toast": "Tost", "tray_bake": "Fırın yemeği", "bowl": "Kase", "soup": "Çorba",
})


def label(code, lang):
    english = code.replace("_", " ").replace("-", " ").capitalize()
    return TURKISH.get(code, english) if lang == "tr" else english


def parse(params):
    result = {}
    for key, raw in params.items():
        if key not in ALLOWED or len(params.getlist(key)) != 1 or len(raw) > (400 if key in LISTS else 100):
            raise ValidationError({key[:60]: "Unknown, repeated or too long."})
        value = raw.strip()
        if key in FLAGS:
            if value not in ("true", "false"):
                raise ValidationError({key: "Expected true or false."})
            value = value == "true"
        elif key in LISTS:
            items = value.split(",")
            if len(items) > 20 or len(items) != len(set(items)) or not all(
                    re.fullmatch(r"[a-z0-9_-]{1,50}", i) for i in items):
                raise ValidationError({key: "Use 1–20 unique codes."})
            catalog = LISTS[key]
            if catalog is Ingredient:
                if not all(re.fullmatch("[1-9][0-9]{0,17}", i) for i in items):
                    raise ValidationError({key: "Expected positive ingredient IDs."})
                items = list(map(int, items))
            if isinstance(catalog, type):
                catalog = catalog.objects.filter(pk__in=items).values_list("pk", flat=True)
            if catalog is not None and set(items).difference(catalog):
                raise ValidationError({key: "Unknown option."})
            value = items
        elif key in INTEGERS or key in NUMBERS or key == "min_average_rating":
            # Preserve the exact per-serving strings emitted by the nutrition endpoint.
            pattern = r"[0-9]{1,9}"
            if key in NUMBERS:
                pattern = r"[0-9]{1,18}(?:\.[0-9]{1,60})?"
            elif key == "min_average_rating":
                pattern = r"[0-9]{1,9}(?:\.[0-9]{1,10})?"
            if not re.fullmatch(pattern, value):
                raise ValidationError({key: "Expected a nonnegative number."})
            value = int(value) if key in INTEGERS else Decimal(value)
            if "rating" in key and key != "min_rating_count" and not 1 <= value <= 5:
                raise ValidationError({key: "Use 1–5."})
        elif key == "page":
            if value != "last" and not re.fullmatch("[1-9][0-9]{0,8}", value):
                raise ValidationError({"page": "Invalid page."})
        elif key == "search":
            if value and not normalize(value):
                raise ValidationError({"search": "Enter a search term."})
        elif key != "format":
            choices = {"diet_type": DietType.values, "lang": ("tr", "en"), "language": ("tr", "en"),
                       "match_mode": ("all", "any"), "ordering": ORDERS + tuple("-" + o for o in ORDERS)}
            if value not in choices[key]:
                raise ValidationError({key: "Invalid choice."})
        result[key] = value
    for key in result:
        if key.startswith("min_") and result[key] > result.get("max_" + key[4:], result[key]):
            raise ValidationError({key: "Minimum exceeds maximum."})
    if "lang" in result and "language" in result:
        raise ValidationError("Select one language.")
    if result.get("format", "json") not in ("json", "api"):
        raise ValidationError({"format": "Invalid format."})
    if result.get("previously_cooked") and result.get("never_cooked"):
        raise ValidationError("Conflicting history filters.")
    if set(result.get("include_ingredients", [])) & set(result.get("exclude_ingredients", [])):
        raise ValidationError("Conflicting ingredients.")
    return result


def search(rows, text, optional):
    query = normalize(text)
    lines = RecipeIngredient.objects.filter(recipe_id=OuterRef("pk"))
    if not optional:
        lines = lines.filter(optional=False)
    foods = ranked(Ingredient.objects.all(), text, translated=False).order_by()
    lines = lines.filter(ingredient_id__in=foods.values("pk"))
    rows = rows.alias(
        tr=original("name_tr"), en=original("name_en"), detail_tr=original("description_tr"),
        detail_en=original("description_en"), culture=original("cuisine_id"),
        **{key + "_text": original_array(key) for key in ("categories", "tags")},
    )
    title = Q(tr__contains=query) | Q(en__contains=query)
    detail = Q(detail_tr__contains=query) | Q(detail_en__contains=query)
    codes = [code for code, name in TURKISH.items() if query in normalize(name)]
    metadata = Q(culture__contains=query) | Q(cuisine_id__in=codes)
    for key in ("categories", "tags"):
        metadata |= Q(**{key + "_text__contains": query}) | Q(**{key + "__overlap": codes})
    scores = [When(Q(tr=query) | Q(en=query), then=Value(6.0)), When(title, then=Value(5.0)),
              When(Exists(lines), then=Value(4.0)), When(metadata, then=Value(3.0)),
              When(detail, then=Value(2.0))]
    if len(query) >= 4:  # Suppress noisy matches for short words.
        rows = rows.alias(sim=Greatest(TrigramSimilarity("tr", query), TrigramSimilarity("en", query)))
        scores.append(When(sim__gte=0.32, then=F("sim")))
    return rows.annotate(relevance=Case(*scores, default=Value(0.0), output_field=FloatField())).filter(relevance__gt=0)


def original_array(key):
    joined = Func(F(key), Value(" "), function="array_to_string", output_field=TextField())
    return Func(joined, Value("_-"), Value("  "), function="translate", output_field=TextField())


class FilterOptions(APIView):
    def get(self, request):
        params = parse(request.query_params)
        if set(params) - {"lang", "language", "format"}:
            raise ValidationError("Only language can be selected.")
        lang = params.get("language", language(request))
        rows = visible(request.user).order_by().values_list("categories", "tags")
        categories, tags = set(), set()
        for cats, labels in rows:
            categories.update(cats)
            tags.update(labels)

        def options(codes):
            return [{"code": code, "label": label(code, lang)} for code in codes]

        return Response(dict(language=lang, cuisines=options(Cuisine.objects.values_list("code", flat=True)),
            meal_types=options(MealType.values), categories=options(sorted(categories)), tags=options(sorted(tags)),
            equipment=options(Equipment.objects.values_list("code", flat=True)), diets=options(DietType.values),
            special_diets=options(SpecialDiet.values), difficulties=options(CookingSkill.values),
            orderings=options(ORDERS)))


def kitchen_filter(rows, user, params):
    if not any(params.get(k) for k in ("available_equipment_only", "use_profile_time", "use_profile_skill")):
        return rows
    kitchen = KitchenPreferences.objects.filter(user=user).first()
    if not kitchen:
        return rows.none()
    if params.get("available_equipment_only"):
        if not kitchen.equipment_known:
            return rows.none()
        available = kitchen.available_equipment.values("pk")
        missing = rows.model.equipment.through.objects.filter(recipe_id=OuterRef("pk")).exclude(
            equipment_id__in=available)
        rows = rows.filter(~Exists(missing))
    if params.get("use_profile_time"):
        if kitchen.max_prep_minutes is not None:
            rows = rows.filter(prep_minutes__lte=kitchen.max_prep_minutes)
        if kitchen.max_cooking_minutes is not None:
            rows = rows.filter(cook_minutes__lte=kitchen.max_cooking_minutes)
    if params.get("use_profile_skill"):
        level = CookingSkill.values.index(kitchen.cooking_skill)
        rows = rows.filter(difficulty__in=CookingSkill.values[:level + 1])
    return rows


def candidates(rows, user, p):
    rows = rows.alias(duration=F("prep_minutes") + F("cook_minutes"))
    for key, field in (("meal_type", "meal_types"), ("category", "categories"), ("tags", "tags")):
        if key in p:
            rows = rows.filter(**{field + "__overlap": p[key]})
    for key in ("cuisine", "difficulty"):
        if key in p:
            rows = rows.filter(**{key + "__in": p[key]})
    for key in INTEGERS | {"min_average_rating"}:
        if key in p:
            field = key[4:].replace("total_minutes", "duration")
            rows = rows.filter(**{field + ("__gte" if key.startswith("min_") else "__lte"): p[key]})
    if "is_system" in p:
        rows = rows.filter(is_system=p["is_system"])
    if p.get("favorites_only"):
        rows = rows.filter(is_favorite=True)
    if p.get("previously_cooked"):
        rows = rows.filter(times_cooked__gt=0)
    if p.get("never_cooked"):
        rows = rows.filter(times_cooked=0)
    if p.get("exclude_do_not_recommend"):
        rows = rows.exclude(recommendation_preference="never")
    for code in p.get("equipment", []):
        rows = rows.filter(equipment=code)
    rows = kitchen_filter(rows, user, p)
    optional = p.get("include_optional", False)
    lines = RecipeIngredient.objects.filter(recipe_id=OuterRef("pk"))
    if not optional:
        lines = lines.filter(optional=False)
    required = p.get("include_ingredients", [])
    if p.get("match_mode", "all") == "all":
        for pk in required:
            rows = rows.filter(Exists(lines.filter(ingredient_id=pk)))
    elif required:
        rows = rows.filter(Exists(lines.filter(ingredient_id__in=required)))
    if p.get("exclude_ingredients"):
        rows = rows.filter(~Exists(lines.filter(ingredient_id__in=p["exclude_ingredients"])))
    if p.get("search"):
        rows = search(rows, p["search"], optional)
    return rows


def nutrient_match(values, bounds):
    for key, limit in bounds.items():
        amount = values[NUTRIENTS[key[4:]]]
        if amount is None:
            return False
        if key.startswith("min_") and Decimal(amount) < limit:
            return False
        if key.startswith("max_") and Decimal(amount) > limit:
            return False
    return True


def discover(rows, user, params, lang):
    rows = candidates(rows, user, params)
    order = params.get("ordering", "-relevance" if params.get("search") else "name")
    desc = order.startswith("-")
    key = order.lstrip("-")
    field = {"name": "name_" + lang, "total_minutes": "duration"}.get(key, key)
    if key == "relevance" and not params.get("search"):
        rows = rows.annotate(relevance=Value(0))
    bounds = {k: params[k] for k in NUMBERS if k in params}
    screening = params.get("compatible_only") or params.get("use_profile_preferences") or any(
        k in params for k in ("diet_type", "exclude_allergens", "special_diets"))
    if not screening and not bounds and key not in NUTRIENTS:
        sort = F(field).desc(nulls_last=True) if desc else F(field).asc(nulls_last=True)
        return rows.order_by(sort, "pk")

    policy = SearchPolicy(user, params) if screening else None
    optional = params.get("include_optional", False)
    # Fetch shared food objects once even when thousands of lines use the same ingredient.
    foods = Ingredient.objects.select_related("nutrition").prefetch_related("translations")
    if policy:
        foods = foods.select_related("assessment__source").prefetch_related(evidence_rows())
    lines = RecipeIngredient.objects.prefetch_related(Prefetch("ingredient", queryset=foods))
    if not optional:
        lines = lines.filter(optional=False)
    if key == "total_minutes":
        field = key
    matches, missing = [], []
    for recipe in rows.order_by("pk").prefetch_related(Prefetch("ingredients", queryset=lines)):
        selected = bool(recipe.ingredients.all())
        if not selected and (bounds or policy):
            continue
        nutrition = recipe_nutrition(recipe, recipe.default_servings, include_optional=optional) if selected else None
        values = nutrition["per_serving_nutrition"] if nutrition else {}
        if not nutrient_match(values, bounds):
            continue
        if policy:
            result = evaluate(recipe, user, include_optional=optional, nutrition=nutrition, policy=policy)
            if result["overall_status"] != OK:
                continue
        if key in NUTRIENTS:
            value = values.get(NUTRIENTS[key])
            value = Decimal(value) if value is not None else None
        else:
            value = getattr(recipe, field)
        if value is None:
            missing.append(recipe)
        else:
            matches.append((value, recipe))
    # Python sort preserves the incoming UUID order even for descending ties.
    matches.sort(key=lambda pair: pair[0], reverse=desc)
    return [recipe for _, recipe in matches] + missing
