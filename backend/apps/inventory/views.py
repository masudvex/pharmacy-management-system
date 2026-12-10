from datetime import timedelta

from django.db.models import F, Min, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import generics, mixins, status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.accounts.models import Branch, Role
from apps.catalog.models import Product
from apps.core.models import AuditLog
from apps.core.permissions import has_role, scope_to_branch

from . import services
from .models import GoodsReceipt, Stock, StockLedger
from .serializers import (
    AdjustmentInSerializer,
    LedgerSerializer,
    ReceiptInSerializer,
    ReceiptSerializer,
    StockRowSerializer,
    StockSummarySerializer,
)


def branch_for_request(request, explicit=None):
    """Head office may act on any branch; others only on their own."""
    user = request.user
    branch_id = explicit or request.query_params.get("branch") or user.branch_id
    if not branch_id:
        raise ValidationError({"branch": "Choose a branch."})
    if not user.is_head_office and int(branch_id) != user.branch_id:
        raise PermissionDenied("You can only work with your own branch.")
    return int(branch_id)


class StockSummaryView(generics.ListAPIView):
    """
    GET /inventory/stock/?branch=3&q=napa&low=1
    One row per product: sellable quantity at the branch and its nearest expiry.
    """

    serializer_class = StockSummarySerializer

    def get_queryset(self):
        branch_id = branch_for_request(self.request)
        today = timezone.localdate()
        in_branch = Q(batches__stock__branch_id=branch_id, batches__expiry_date__gt=today)
        qs = Product.objects.filter(is_active=True).annotate(
            quantity=Coalesce(Sum("batches__stock__quantity", filter=in_branch), 0),
            nearest_expiry=Min(
                "batches__expiry_date", filter=in_branch & Q(batches__stock__quantity__gt=0)
            ),
        )
        q = self.request.query_params.get("q")
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(generic_name__icontains=q) | Q(sku__iexact=q) | Q(barcode=q))
        if self.request.query_params.get("low") == "1":
            qs = qs.filter(quantity__lte=F("reorder_level"))
        if self.request.query_params.get("in_stock") == "1":
            qs = qs.filter(quantity__gt=0)
        return qs.order_by("name")


class StockRowViewSet(viewsets.ReadOnlyModelViewSet):
    """GET /inventory/batches/?branch=3&product=12 — stock per batch."""

    serializer_class = StockRowSerializer
    filterset_fields = ["branch", "batch__product"]

    def get_queryset(self):
        qs = Stock.objects.select_related("branch", "batch", "batch__product").filter(quantity__gt=0)
        product = self.request.query_params.get("product")
        if product:
            qs = qs.filter(batch__product_id=product)
        return scope_to_branch(qs, self.request.user).order_by("batch__expiry_date")


class ExpiringView(generics.ListAPIView):
    """GET /inventory/expiring/?days=90&branch=3 — batches expiring soon (or already expired)."""

    serializer_class = StockRowSerializer

    def get_queryset(self):
        days = int(self.request.query_params.get("days", 90))
        limit = timezone.localdate() + timedelta(days=days)
        qs = Stock.objects.select_related("branch", "batch", "batch__product").filter(
            quantity__gt=0, batch__expiry_date__lte=limit
        )
        if self.request.query_params.get("branch"):
            qs = qs.filter(branch_id=branch_for_request(self.request))
        return scope_to_branch(qs, self.request.user).order_by("batch__expiry_date")


class GoodsReceiptViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Receive stock from suppliers (head office / warehouse)."""

    permission_classes = [has_role(Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE)]
    serializer_class = ReceiptSerializer
    queryset = GoodsReceipt.objects.select_related("branch", "received_by").prefetch_related(
        "lines__batch__product"
    )
    search_fields = ["code", "supplier_name", "supplier_invoice_no"]

    def create(self, request, *args, **kwargs):
        data = ReceiptInSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        branch = data.validated_data.get("branch") or Branch.main()
        receipt = services.receive_goods(
            branch=branch,
            supplier_name=data.validated_data["supplier_name"],
            supplier_invoice_no=data.validated_data.get("supplier_invoice_no", ""),
            note=data.validated_data.get("note", ""),
            lines=data.validated_data["lines"],
            user=request.user,
        )
        return Response(ReceiptSerializer(receipt).data, status=status.HTTP_201_CREATED)


class AdjustmentView(generics.GenericAPIView):
    """POST /inventory/adjustments/ — managers correct stock with a reason."""

    permission_classes = [has_role(Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE, Role.BRANCH_MANAGER)]
    serializer_class = AdjustmentInSerializer

    def post(self, request):
        data = self.get_serializer(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        branch_id = branch_for_request(request, v.get("branch") and v["branch"].id)
        stock = services.adjust_stock(branch_id, v["batch"], v["change"], v["reason"], request.user, v["note"])
        AuditLog.log(request.user, "stock.adjust", stock, change=v["change"], reason=v["reason"], note=v["note"])
        return Response(StockRowSerializer(stock).data, status=status.HTTP_201_CREATED)


class LedgerView(generics.ListAPIView):
    """GET /inventory/ledger/?branch=3&product=12 — full movement history."""

    serializer_class = LedgerSerializer
    filterset_fields = ["branch", "product", "reason", "ref_type", "ref_id"]

    def get_queryset(self):
        qs = StockLedger.objects.select_related("branch", "product", "batch", "user")
        return scope_to_branch(qs, self.request.user)
