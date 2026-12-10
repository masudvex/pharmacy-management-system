from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("shop/orders", views.ShopOrders, basename="shop-order")
router.register("shop/returns", views.ShopReturns, basename="shop-return")
router.register("online-orders", views.OnlineOrderViewSet, basename="online-order")

urlpatterns = [
    path("shop/register/", views.register),
    path("shop/config/", views.shop_config),
    path("shop/products/", views.ShopProducts.as_view()),
    path("shop/profile/", views.shop_profile),
    path("shop/prescription/<int:pk>/", views.prescription_file),
    path("shop/pay/callback/sslcommerz/<str:result>/", views.callback_ssl),
    path("shop/pay/callback/bkash/", views.callback_bkash),
    path("shop/pay/mock/complete/", views.mock_complete),
    path("riders/", views.riders),
] + router.urls
