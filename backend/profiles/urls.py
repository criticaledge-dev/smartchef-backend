from django.urls import path

from .dietary_views import DietaryOptionsView, DietaryView
from .kitchen_views import KitchenOptionsView, KitchenView, MealScheduleView
from .views import ProfileView, WeightHistoryView

urlpatterns = [
    path("kitchen/", KitchenView.as_view(), name="kitchen"),
    path("kitchen/options/", KitchenOptionsView.as_view(), name="kitchen-options"),
    path("meal-schedule/", MealScheduleView.as_view(), name="meal-schedule"),
    path("dietary/", DietaryView.as_view(), name="dietary"),
    path("dietary/options/", DietaryOptionsView.as_view(), name="dietary-options"),
    path("", ProfileView.as_view(), name="profile"),
    path("weight-history/", WeightHistoryView.as_view(), name="weight-history"),
]
