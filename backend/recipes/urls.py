from django.urls import path

from .views import RecipeCollection, RecipeDetail, RecipeList

urlpatterns = [
    path("", RecipeCollection.as_view(), name="recipes"),
    path("mine/", RecipeList.as_view(mine=True), name="my-recipes"),
    path("<uuid:pk>/", RecipeDetail.as_view(), name="recipe-detail"),
]
