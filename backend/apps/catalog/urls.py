from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("products", views.ProductViewSet, basename="product")
router.register("categories", views.CategoryViewSet)
router.register("manufacturers", views.ManufacturerViewSet)

urlpatterns = router.urls
