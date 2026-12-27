from django.urls import path

from . import plan_views, views

urlpatterns = [
    path("meal-distribution/", plan_views.DistributionView.as_view(), name="meal-distribution"),
    path("training-schedule/", plan_views.TrainingView.as_view(), name="training-schedule"),
    path("daily-plan/", plan_views.PlanView.as_view(), name="daily-plan"),
    path("weekly-plan/", plan_views.PlanView.as_view(weekly=True), name="weekly-plan"),
    path("distribution-presets/", plan_views.DistributionPresetsView.as_view(), name="distribution-presets"),
    path("targets/", views.TargetView.as_view(), name="nutrition-targets"),
    path("macros/", views.MacroView.as_view(), name="nutrition-macros"),
    path("macro-presets/", views.PresetView.as_view(), name="nutrition-macro-presets"),
    path("energy/", views.EnergyView.as_view(), name="nutrition-energy"),
    path("settings/", views.SettingsView.as_view(), name="nutrition-settings"),
    path("references/", views.ReferenceList.as_view(), name="nutrition-references"),
    path("references/<slug:slug>/", views.ReferenceDetail.as_view(), name="nutrition-reference"),
    path("methods/", views.MethodsView.as_view(), name="nutrition-methods"),
]
