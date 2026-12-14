"""Root URL configuration. Every endpoint lives under /api/v1/."""

from django.urls import include, path

api_v1_patterns = [
    path("", include("accounts.urls")),
    path("", include("wallet.urls")),
    path("", include("payments.urls")),
    path("", include("consultations.urls")),
]

urlpatterns = [
    path("api/v1/", include(api_v1_patterns)),
]
