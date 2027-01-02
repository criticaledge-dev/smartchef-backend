from django.urls import path

from .views import Shopping


def endpoint(action, *methods):
    return Shopping.as_view(action=action, http_method_names=[*methods, "options"])


detail = "lists/<uuid:pk>/"
urlpatterns = [
    path("lists/", endpoint("lists", "get", "post"), name="shopping-lists"),
    path(detail, endpoint("lists", "get", "patch", "delete"), name="shopping-detail"),
    path(detail + "items/", endpoint("items", "get", "post"), name="shopping-items"),
    path(detail + "items/<uuid:item_id>/", endpoint("items", "patch", "delete"), name="shopping-item"),
    path(detail + "from-recipes/", endpoint("recipes", "post"), name="shopping-recipes"),
    path(detail + "from-low-stock/", endpoint("low", "post"), name="shopping-low"),
    path(detail + "transfer/", endpoint("transfer", "post"), name="shopping-transfer"),
]
