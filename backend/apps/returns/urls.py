from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("returns", views.ReturnViewSet, basename="return")
router.register("refunds", views.RefundViewSet, basename="refund")

urlpatterns = router.urls
