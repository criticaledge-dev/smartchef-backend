from decimal import Decimal

from rest_framework import filters, generics, serializers
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from .models import STATES, Ingredient, IngredientCategory, IngredientNutrition
from .nutrients import NUTRIENTS, calculate_ingredient_nutrition


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ("id", "name", "slug")


class IngredientPagination(PageNumberPagination):
    page_size = 10


class CatalogFilters(serializers.Serializer):
    category = serializers.SlugField(required=False)
    preparation_state = serializers.ChoiceField(choices=STATES, required=False)
    has_nutrition = serializers.BooleanField(required=False)


class IngredientList(generics.ListAPIView):
    serializer_class = IngredientSerializer
    pagination_class = IngredientPagination
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ["name", "slug"]
    ordering_fields = ["name", "slug", "id"]

    def get_queryset(self):
        # A missing query parameter is not an unchecked HTML checkbox.
        query = CatalogFilters(data=self.request.query_params.dict())
        query.is_valid(raise_exception=True)
        data = query.validated_data
        rows = Ingredient.objects.filter(is_active=True).only("id", "name", "slug")
        if "category" in data:
            rows = rows.filter(category__slug=data["category"], category__is_active=True)
        if "preparation_state" in data:
            rows = rows.filter(preparation_state=data["preparation_state"])
        if "has_nutrition" in data:
            rows = rows.filter(nutrition__isnull=not data["has_nutrition"])
        return rows

    def filter_queryset(self, queryset):
        rows = super().filter_queryset(queryset)
        return rows.order_by(*rows.query.order_by, "id") if rows.query.order_by else rows


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = IngredientCategory
        fields = ("id", "name", "slug")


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


class DetailSerializer(serializers.ModelSerializer):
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

    def get_object(self):
        if self.kwargs["pk"] > 2**63 - 1:
            raise NotFound()
        return super().get_object()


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
