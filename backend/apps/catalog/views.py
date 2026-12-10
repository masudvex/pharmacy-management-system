from django.contrib.postgres.search import TrigramSimilarity
from django.db.models import Q, Sum
from django.db.models.functions import Coalesce, Greatest
from django.utils import timezone
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.core.permissions import ReadOnlyOrRoles
from apps.inventory.models import Stock

from .models import Category, Manufacturer, Product
from .serializers import CategorySerializer, ManufacturerSerializer, ProductSerializer

CATALOG_EDITORS = (Role.OWNER, Role.MANAGER_HO)


class ProductViewSet(viewsets.ModelViewSet):
    """
    GET /products/?q=napa            fuzzy search by name, generic, SKU or barcode
    GET /products/?q=...&branch=3    also returns sellable stock at branch 3
    GET /products/{id}/stock/        stock of this product in every branch
    """

    serializer_class = ProductSerializer
    permission_classes = [ReadOnlyOrRoles]
    write_roles = CATALOG_EDITORS
    filterset_fields = ["category", "manufacturer", "form", "is_rx", "is_active"]
    ordering_fields = ["name", "mrp"]

    def get_queryset(self):
        qs = Product.objects.select_related("manufacturer", "category")
        q = self.request.query_params.get("q", "").strip()
        if q:
            exact = qs.filter(Q(barcode=q) | Q(sku__iexact=q))
            if exact.exists():
                qs = exact
            else:
                qs = (
                    qs.annotate(
                        sim=Greatest(
                            TrigramSimilarity("name", q), TrigramSimilarity("generic_name", q)
                        )
                    )
                    .filter(Q(name__icontains=q) | Q(generic_name__icontains=q) | Q(sim__gt=0.2))
                    .order_by("-sim", "name")
                )
        branch = self.request.query_params.get("branch")
        if branch:
            today = timezone.localdate()
            qs = qs.annotate(
                stock=Coalesce(
                    Sum(
                        "batches__stock__quantity",
                        filter=Q(
                            batches__stock__branch_id=branch,
                            batches__expiry_date__gt=today,
                        ),
                    ),
                    0,
                )
            )
        return qs

    @action(detail=True, methods=["get"])
    def stock(self, request, pk=None):
        """Sellable quantity of one product in every branch (for 'check other branches')."""
        today = timezone.localdate()
        rows = (
            Stock.objects.filter(batch__product_id=pk, batch__expiry_date__gt=today, quantity__gt=0)
            .values("branch_id", "branch__name", "branch__code")
            .annotate(quantity=Sum("quantity"))
            .order_by("-quantity")
        )
        return Response(list(rows))


class CategoryViewSet(viewsets.ModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [ReadOnlyOrRoles]
    write_roles = CATALOG_EDITORS
    pagination_class = None


class ManufacturerViewSet(viewsets.ModelViewSet):
    queryset = Manufacturer.objects.all()
    serializer_class = ManufacturerSerializer
    permission_classes = [ReadOnlyOrRoles]
    write_roles = CATALOG_EDITORS
    search_fields = ["name"]
