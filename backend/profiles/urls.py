from django.urls import path

from .views import ProfileView, WeightHistoryView

urlpatterns = [
    path("", ProfileView.as_view(), name="profile"),
    path("weight-history/", WeightHistoryView.as_view(), name="weight-history"),
]
