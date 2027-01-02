from django.urls import path

from .cooking_views import CookingStockView
from .availability_views import AvailabilityView
from .discovery import FilterOptions
from .views import RecipeCollection, RecipeDetail, RecipeList, RecipeNutrition, ScaleRecipe
from .personal import Activity, Cook, Favorites, History, HistoryItem, Statistics

urlpatterns = [
    path("<uuid:pk>/cook/preview/", CookingStockView.as_view()),
    path("<uuid:pk>/cook/confirm/", CookingStockView.as_view(confirm=True)),
    path("cooking-history/<uuid:pk>/stock/preview/", CookingStockView.as_view(existing=True)),
    path("cooking-history/<uuid:pk>/stock/confirm/", CookingStockView.as_view(existing=True, confirm=True)),
    path("cooking-history/<uuid:pk>/stock/reverse/", CookingStockView.as_view(reverse=True)),
    path("available/", AvailabilityView.as_view(), name="recipes-available"),
    path("<uuid:pk>/availability/", AvailabilityView.as_view(), name="recipe-availability"),
    path("filters/", FilterOptions.as_view(), name="recipe-filters"),
    path("<uuid:pk>/compatibility/", RecipeNutrition.as_view(compatibility=True), name="recipe-compatibility"),
    path("<uuid:pk>/nutrition/", RecipeNutrition.as_view(), name="recipe-nutrition"),
    path("<uuid:pk>/scale/", ScaleRecipe.as_view(), name="recipe-scale"),
    path("favorites/", Favorites.as_view()),
    path("statistics/", Statistics.as_view()),
    path("cooking-history/", History.as_view()),
    path("cooking-history/<uuid:pk>/", HistoryItem.as_view()),
    path("<uuid:pk>/cook/", Cook.as_view()),
    *[path(f"<uuid:pk>/{action}/", Activity.as_view(action=action))
      for action in ("favorite", "rating", "note", "preference")],
    path("", RecipeCollection.as_view(), name="recipes"),
    path("mine/", RecipeList.as_view(mine=True), name="my-recipes"),
    path("<uuid:pk>/", RecipeDetail.as_view(), name="recipe-detail"),
]
