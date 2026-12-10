from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("inventory/batches", views.StockRowViewSet, basename="stock-row")
router.register("inventory/receipts", views.GoodsReceiptViewSet, basename="receipt")

urlpatterns = [
    path("inventory/stock/", views.StockSummaryView.as_view(), name="stock-summary"),
    path("inventory/expiring/", views.ExpiringView.as_view(), name="expiring"),
    path("inventory/adjustments/", views.AdjustmentView.as_view(), name="adjustment"),
    path("inventory/ledger/", views.LedgerView.as_view(), name="ledger"),
] + router.urls
