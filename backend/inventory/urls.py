from django.urls import path

from .views import Bulk, InventoryDetail, InventoryList, Locations, Summary

urlpatterns = [
    path("", InventoryList.as_view(), name="inventory-list"),
    path("summary/", Summary.as_view(), name="inventory-summary"),
    path("storage-locations/", Locations.as_view(), name="inventory-locations"),
    path("bulk/", Bulk.as_view(), name="inventory-bulk"),
    path("<uuid:pk>/", InventoryDetail.as_view(), name="inventory-detail"),
]
