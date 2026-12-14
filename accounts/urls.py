from django.urls import path

from . import views

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/login/", views.LoginView.as_view(), name="login"),
    path("providers/", views.ProviderListView.as_view(), name="provider-list"),
    path("providers/me/", views.ProviderMeView.as_view(), name="provider-me"),
]
