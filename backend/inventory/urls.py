from django.urls import path

from .expiration_views import ExpirationSummary, Expiring, Inbox, Preferences, ReadState

from .views import LotMovements, MovementHistory, StockSummary, ThresholdDetail, Thresholds
from .views import Bulk, InventoryDetail, InventoryList, Locations, Summary

urlpatterns = [
    path("expiring/", Expiring.as_view(), name="inventory-expiring"),
    path("expiration-summary/", ExpirationSummary.as_view(), name="inventory-expiration-summary"),
    path("reminder-preferences/", Preferences.as_view(), name="inventory-reminder-preferences"),
    path("reminders/", Inbox.as_view(), name="inventory-reminders"),
    path("reminders/<uuid:pk>/", ReadState.as_view(), name="inventory-reminder-detail"),
    path("movements/", MovementHistory.as_view(), name="stock-movements"),
    path("<uuid:pk>/movements/", LotMovements.as_view(), name="stock-lot-movements"),
    path("stock-summary/", StockSummary.as_view(), name="stock-summary"),
    path("low-stock/", StockSummary.as_view(low_only=True), name="low-stock"),
    path("thresholds/", Thresholds.as_view(), name="stock-thresholds"),
    path("thresholds/<int:ingredient_id>/", ThresholdDetail.as_view(), name="stock-threshold"),
    path("", InventoryList.as_view(), name="inventory-list"),
    path("summary/", Summary.as_view(), name="inventory-summary"),
    path("storage-locations/", Locations.as_view(), name="inventory-locations"),
    path("bulk/", Bulk.as_view(), name="inventory-bulk"),
    path("<uuid:pk>/", InventoryDetail.as_view(), name="inventory-detail"),
]
