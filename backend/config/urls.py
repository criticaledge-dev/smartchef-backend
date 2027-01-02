from django.urls import include, path

from core.views import health
from ingredients.allergens import IngredientAllergens
from ingredients.views import Autocomplete, CategoryList, IngredientAmounts, IngredientDetail, IngredientList, Translations

urlpatterns = [
    path("api/v1/shopping/", include("shopping.urls")),
    path("api/v1/inventory/", include("inventory.urls")),
    path("api/v1/ingredients/<int:pk>/allergens/", IngredientAllergens.as_view(), name="ingredient-allergens"),
    path("api/v1/recipes/", include("recipes.urls")),
    path("api/v1/nutrition/", include("nutrition.urls")),
    path("api/v1/ingredients/", IngredientList.as_view(), name="ingredients"),
    path("api/v1/ingredients/categories/", CategoryList.as_view(), name="ingredient-categories"),
    path("api/v1/ingredients/autocomplete/", Autocomplete.as_view(), name="ingredient-autocomplete"),
    path("api/v1/ingredients/<int:pk>/translations/", Translations.as_view(), name="ingredient-translations"),
    path("api/v1/ingredients/<int:pk>/", IngredientDetail.as_view(), name="ingredient-detail"),
    path("api/v1/ingredients/<int:pk>/nutrition/", IngredientAmounts.as_view(), name="ingredient-nutrition"),
    path("health/", health, name="health"),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/profile/", include("profiles.urls")),
]
