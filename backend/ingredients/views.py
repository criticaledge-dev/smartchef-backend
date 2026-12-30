from decimal import Decimal

from django.db.models import Exists, OuterRef
from rest_framework import filters, generics, serializers
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from .localization import category_label, language, normalize, state_label
from .models import STATES, Ingredient, IngredientCategory, IngredientNutrition, IngredientTranslation
from .nutrients import NUTRIENTS, calculate_ingredient_nutrition
from .search import MATCHES, localized, ranked


def localization_requested(request):
    return "lang" in request.query_params or "Accept-Language" in request.headers


def labels(food, lang):
    return {
        "display_name": food.translated or getattr(food, "english", None) or food.name,
        "display_language": lang if food.translated else "en",
        "translation_available": bool(food.translated),
        "localized_category": category_label(food.category, lang),
        "localized_preparation_state": state_label(food.preparation_state, lang),
    }


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ("id", "name", "slug")

    def to_representation(self, instance):
        result = super().to_representation(instance)
        request = self.context["request"]
        if localization_requested(request):
            result.update(labels(instance, language(request)))
            if hasattr(instance, "match_rank"):
                result["match_type"] = MATCHES[instance.match_rank]
        return result


class IngredientPagination(PageNumberPagination):
    page_size = 10


class CatalogFilters(serializers.Serializer):
    category = serializers.SlugField(required=False)
    preparation_state = serializers.ChoiceField(choices=STATES, required=False)
    has_nutrition = serializers.BooleanField(required=False)


class IngredientList(generics.ListAPIView):
    serializer_class = IngredientSerializer
    pagination_class = IngredientPagination
    filter_backends = [filters.OrderingFilter]
    ordering_fields = ["name", "slug", "id"]

    def get_queryset(self):
        # A missing query parameter is not an unchecked HTML checkbox.
        query = CatalogFilters(data=self.request.query_params.dict())
        query.is_valid(raise_exception=True)
        data = query.validated_data
        rows = Ingredient.objects.filter(is_active=True)
        if localization_requested(self.request):
            rows = localized(rows, language(self.request))
        else:
            rows = rows.only("id", "name", "slug")
        if "category" in data:
            rows = rows.filter(category__slug=data["category"], category__is_active=True)
        if "preparation_state" in data:
            rows = rows.filter(preparation_state=data["preparation_state"])
        if "has_nutrition" in data:
            rows = rows.filter(nutrition__isnull=not data["has_nutrition"])
        return rows

    def filter_queryset(self, queryset):
        rows = super().filter_queryset(queryset)
        search = self.request.query_params.get("search", "").strip()
        if len(search) > 255:
            raise serializers.ValidationError({"search": "Maximum 255 characters."})
        if search:
            return ranked(rows, search, translated=localization_requested(self.request))
        return rows.order_by(*rows.query.order_by, "id") if rows.query.order_by else rows


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IngredientCategory
        fields = ("id", "name", "slug")

    def to_representation(self, instance):
        result = super().to_representation(instance)
        request = self.context["request"]
        if localization_requested(request):
            lang = language(request)
            result.update(display_name=category_label(instance, lang), display_language=lang)
        return result


class CategoryList(generics.ListAPIView):
    queryset = IngredientCategory.objects.filter(is_active=True)
    serializer_class = CategorySerializer


class NutritionSerializer(serializers.ModelSerializer):
    class Meta:
        model = IngredientNutrition
        fields = NUTRIENTS


class SourceSerializer(serializers.ModelSerializer):
    class Meta:
        model = IngredientNutrition
        fields = ("source_name", "source_food_id", "source_url", "dataset_type", "dataset_version",
                  "imported_at", "source_description", "license")


class DetailSerializer(IngredientSerializer):
    category = CategorySerializer(read_only=True)
    source = SourceSerializer(source="nutrition", read_only=True, allow_null=True)
    nutrition_per_100g = NutritionSerializer(source="nutrition", read_only=True, allow_null=True)

    class Meta:
        model = Ingredient
        fields = ("id", "name", "slug", "category", "description", "preparation_state", "image_url",
                  "image_source", "is_active", "created_at", "updated_at", "source", "nutrition_per_100g")


class IngredientDetail(generics.RetrieveAPIView):
    serializer_class = DetailSerializer
    queryset = Ingredient.objects.filter(is_active=True).select_related("category", "nutrition")

    def get_queryset(self):
        rows = super().get_queryset()
        if localization_requested(self.request):
            return localized(rows, language(self.request))
        return rows

    def get_object(self):
        if self.kwargs["pk"] > 2**63 - 1:
            raise NotFound()
        return super().get_object()


class TranslationSerializer(serializers.ModelSerializer):
    class Meta:
        model = IngredientTranslation
        fields = ("language_code", "display_name", "description", "translation_source", "verification_status")


class Translations(IngredientDetail):
    queryset = Ingredient.objects.filter(is_active=True).only("pk")
    serializer_class = TranslationSerializer

    def get_queryset(self):
        return self.queryset.all()

    def retrieve(self, request, *args, **kwargs):
        return Response(self.get_serializer(self.get_object().translations.all(), many=True).data)


class SuggestionParams(serializers.Serializer):
    q = serializers.CharField(max_length=255)
    limit = serializers.IntegerField(min_value=1, default=10)

    def validate_q(self, value):
        if len(normalize(value).replace(" ", "")) < 2:
            raise serializers.ValidationError("Enter at least two characters.")
        return value


class Autocomplete(generics.GenericAPIView):
    serializer_class = SuggestionParams

    def get(self, request):
        params = self.get_serializer(data=request.query_params.dict())
        params.is_valid(raise_exception=True)
        lang = language(request)
        rows = localized(Ingredient.objects.filter(is_active=True), lang).annotate(
            has_nutrition=Exists(IngredientNutrition.objects.filter(ingredient_id=OuterRef("pk")))
        )
        results = ranked(rows, params.validated_data["q"])[:min(20, params.validated_data["limit"])]
        suggestions = []
        for food in results:
            data = labels(food, lang)
            suggestions.append(dict(
                id=food.pk, original_name=food.name, language_code=data["display_language"],
                preparation_state=food.preparation_state, category=food.category.slug if food.category else None,
                has_nutrition=food.has_nutrition, match_type=MATCHES[food.match_rank], **data
            ))
        return Response(suggestions)


class Quantity(serializers.Serializer):
    grams = serializers.DecimalField(max_digits=15, decimal_places=6, min_value=Decimal(0), default=Decimal(100))


class IngredientAmounts(IngredientDetail):
    def retrieve(self, request, *args, **kwargs):
        food = self.get_object()
        if not hasattr(food, "nutrition"):
            raise NotFound("Nutrition unavailable for this ingredient.")
        if len(request.query_params.getlist("grams")) > 1:
            raise serializers.ValidationError({"grams": "Supply one quantity."})
        query = Quantity(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        grams = query.validated_data["grams"]
        amounts = calculate_ingredient_nutrition(food, grams)
        return Response({"ingredient_id": food.pk, "grams": format(grams, "f"),
                         "nutrients": {k: format(v, "f") if v is not None else None
                                       for k, v in amounts.items()}})
