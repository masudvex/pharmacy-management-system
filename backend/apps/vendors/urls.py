from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("vendors", views.VendorViewSet, basename="vendor")
router.register("vendor-groups", views.VendorGroupViewSet)
router.register("vendor-prices", views.GroupPriceViewSet)
router.register("vendor-orders", views.VendorOrderViewSet, basename="vendor-order")
router.register("portal/orders", views.PortalOrders, basename="portal-order")

urlpatterns = [
    path("vendor-payments/", views.PaymentView.as_view(), name="vendor-payment"),
    path("reports/vendor-ageing/", views.ageing_report, name="vendor-ageing"),
    path("portal/products/", views.PortalProducts.as_view(), name="portal-products"),
    path("portal/account/", views.portal_account, name="portal-account"),
] + router.urls
