from django.db import transaction
from django.db.models import Prefetch, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics
from rest_framework.exceptions import PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from ingredients.localization import language
from .models import Recipe, RecipeIngredient
from .serializers import Detail, RecipeInput, Summary


def visible(user):
    return Recipe.objects.filter(Q(is_system=True) | Q(creator=user), is_active=True)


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
