from django.urls import path

from . import history_views, hydration_views, plan_views, views

urlpatterns = [
    path("hydration/settings/", hydration_views.HydrationSettingsView.as_view(), name="hydration-settings"),
    path("hydration/entries/", hydration_views.EntryList.as_view(), name="water-entries"),
    path("hydration/entries/<uuid:pk>/", hydration_views.EntryDetail.as_view(), name="water-entry"),
    path("hydration/daily/", hydration_views.WaterDaily.as_view(), name="water-daily"),
    path("hydration/history/", hydration_views.WaterHistory.as_view(), name="water-history"),
    path("nutrients/targets/", hydration_views.NutrientsView.as_view(), name="nutrient-targets"),
    path("nutrients/summary/", hydration_views.NutrientsView.as_view(summary=True), name="nutrient-summary"),
    path("history/", history_views.HistoryList.as_view(), name="nutrition-history"),
    path("history/snapshot/", history_views.ManualSnapshot.as_view(), name="nutrition-snapshot"),
    path("history/<uuid:pk>/", history_views.HistoryDetail.as_view(), name="nutrition-history-detail"),
    path("progress/", history_views.ProgressView.as_view(), name="nutrition-progress"),
    path("goals/history/", history_views.GoalList.as_view(), name="nutrition-goals"),
    path("analytics/weight/", history_views.WeightAnalytics.as_view(), name="weight-analytics"),
    path("analytics/trend/", history_views.TrendView.as_view(), name="weight-trend"),
    path("analytics/charts/", history_views.ChartView.as_view(), name="nutrition-charts"),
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
