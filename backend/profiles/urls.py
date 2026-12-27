from django.urls import path

from .dietary_views import DietaryOptionsView, DietaryView
from .views import ProfileView, WeightHistoryView

urlpatterns = [
    path("dietary/", DietaryView.as_view(), name="dietary"),
    path("dietary/options/", DietaryOptionsView.as_view(), name="dietary-options"),
    path("", ProfileView.as_view(), name="profile"),
    path("weight-history/", WeightHistoryView.as_view(), name="weight-history"),
]
