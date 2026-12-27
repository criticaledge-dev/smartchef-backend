from django.urls import include, path

from core.views import health

urlpatterns = [
    path("health/", health, name="health"),
    path("api/v1/auth/", include("accounts.urls")),
    path("api/v1/profile/", include("profiles.urls")),
]
