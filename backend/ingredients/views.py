from rest_framework import filters, generics, serializers
from rest_framework.pagination import PageNumberPagination

from .models import Ingredient


class IngredientSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ingredient
        fields = ("id", "name", "slug")


class IngredientPagination(PageNumberPagination):
    page_size = 10


class IngredientList(generics.ListAPIView):
    queryset = Ingredient.objects.filter(is_active=True)
    serializer_class = IngredientSerializer
    pagination_class = IngredientPagination
    filter_backends = [filters.SearchFilter]
    search_fields = ["name", "slug"]
