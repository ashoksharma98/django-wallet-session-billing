"""Root URL configuration. Every endpoint lives under /api/v1/."""

from django.urls import include, path

api_v1_patterns: list = []

urlpatterns = [
    path("api/v1/", include(api_v1_patterns)),
]
