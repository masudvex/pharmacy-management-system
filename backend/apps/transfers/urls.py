from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("transfers", views.TransferViewSet, basename="transfer")

urlpatterns = router.urls
