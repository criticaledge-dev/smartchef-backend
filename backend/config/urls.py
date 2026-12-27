from django.urls import include, path

from core.views import health
from ingredients.views import IngredientList

urlpatterns = [
    path("api/v1/nutrition/", include("nutrition.urls")),
    path("api/v1/ingredients/", IngredientList.as_view(), name="ingredients"),
    path("health/", health, name="health"),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/profile/", include("profiles.urls")),
]
