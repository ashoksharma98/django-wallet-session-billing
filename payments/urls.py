from django.urls import path

from . import views

urlpatterns = [
    path("recharges/", views.RechargeCreateView.as_view(), name="recharge-create"),
    path("recharges/callback/", views.RechargeCallbackView.as_view(), name="recharge-callback"),
]
