from django.urls import path

from . import views

urlpatterns = [
    path("energy/", views.EnergyView.as_view(), name="nutrition-energy"),
    path("settings/", views.SettingsView.as_view(), name="nutrition-settings"),
    path("references/", views.ReferenceList.as_view(), name="nutrition-references"),
    path("references/<slug:slug>/", views.ReferenceDetail.as_view(), name="nutrition-reference"),
    path("methods/", views.MethodsView.as_view(), name="nutrition-methods"),
]
