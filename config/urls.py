"""Root URL configuration. Every endpoint lives under /api/v1/."""

from django.urls import include, path, re_path

from common.exceptions import not_found_view

api_v1_patterns = [
    path("", include("accounts.urls")),
    path("", include("wallet.urls")),
    path("", include("payments.urls")),
    path("", include("consultations.urls")),
]

urlpatterns = [
    path("api/v1/", include(api_v1_patterns)),
    # Anything else (including a path missing its trailing slash) gets a JSON 404.
    re_path(r"^", not_found_view),
]

handler500 = "common.exceptions.server_error_view"
