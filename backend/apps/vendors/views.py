from django.db.models import OuterRef, Subquery, Sum, Q, DecimalField, Value
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import Branch, Role
from apps.catalog.models import Product
from apps.catalog.serializers import ProductSerializer
from apps.core.permissions import IsVendor, ReadOnlyOrRoles, has_role
from apps.inventory.models import Stock

from . import services
from .models import GroupPrice, LedgerEntry, Vendor, VendorGroup, VendorOrder
from .serializers import (ConfirmIn, GroupPriceSerializer, LedgerSerializer, OrderIn, OrderSerializer, PaymentIn,
                          RejectIn, VendorGroupSerializer, VendorSerializer)

HO = (Role.OWNER, Role.MANAGER_HO)
HO_READ = (Role.OWNER, Role.MANAGER_HO, Role.ACCOUNTANT, Role.WAREHOUSE)


class ReadOrHO(ReadOnlyOrRoles):
    """Head office roles read; owner / HO manager write."""

    def has_permission(self, request, view):
        ok = super().has_permission(request, view)
        return ok and (request.user.is_head_office or request.user.is_superuser)


class VendorGroupViewSet(viewsets.ModelViewSet):
    queryset = VendorGroup.objects.all()
    serializer_class = VendorGroupSerializer
    permission_classes = [ReadOrHO]
    write_roles = HO
    pagination_class = None


class GroupPriceViewSet(viewsets.ModelViewSet):
    queryset = GroupPrice.objects.select_related("product", "group")
    serializer_class = GroupPriceSerializer
    permission_classes = [ReadOrHO]
    write_roles = HO
    filterset_fields = ["group", "product"]


class VendorViewSet(viewsets.ModelViewSet):
    """Vendor accounts. Create with login_username + login_password to give them portal access."""

    serializer_class = VendorSerializer
    permission_classes = [ReadOrHO]
    write_roles = HO
    search_fields = ["name", "code", "phone", "owner_name"]
    filterset_fields = ["group", "is_active"]

    def get_queryset(self):
        bal = LedgerEntry.objects.filter(vendor=OuterRef("pk")).order_by().values("vendor").annotate(s=Sum("amount")).values("s")
        return Vendor.objects.select_related("group", "user").annotate(
            balance_annot=Coalesce(Subquery(bal), Value(0), output_field=DecimalField()))

    @action(detail=True, methods=["get"])
    def ledger(self, request, pk=None):
        rows = LedgerEntry.objects.filter(vendor_id=pk)
        page = self.paginate_queryset(rows)
        return self.get_paginated_response(LedgerSerializer(page, many=True).data)

    @action(detail=True, methods=["get"])
    def ageing(self, request, pk=None):
        return Response(services.ageing(self.get_object()))


class VendorOrderViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """Staff view of wholesale orders.

    POST   /vendor-orders/            staff places an order for a vendor (phone orders)
    POST   /vendor-orders/{id}/confirm|reject|dispatch|deliver|cancel/
    """

    serializer_class = OrderSerializer
    permission_classes = [ReadOrHO]
    filterset_fields = ["status", "vendor", "over_credit_limit"]
    search_fields = ["code", "vendor__name"]
    queryset = VendorOrder.objects.select_related("vendor").prefetch_related("lines__product", "lines__items__batch")

    def _need(self, roles):
        u = self.request.user
        if not (u.is_superuser or u.role in roles):
            raise PermissionDenied("Your role cannot do this step.")

    def _done(self, o):
        return Response(OrderSerializer(self.get_queryset().get(pk=o.pk)).data)

    def create(self, request, *args, **kwargs):
        self._need(HO)
        data = OrderIn(data=request.data)
        data.is_valid(raise_exception=True)
        vendor = data.validated_data.get("vendor")
        if not vendor:
            raise PermissionDenied("Choose the vendor.")
        o = services.place_order(vendor, data.validated_data["lines"], request.user, data.validated_data["note"])
        return Response(OrderSerializer(self.get_queryset().get(pk=o.pk)).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        self._need(HO)
        d = ConfirmIn(data=request.data)
        d.is_valid(raise_exception=True)
        q = {int(k): v for k, v in d.validated_data.get("quantities", {}).items()}
        return self._done(services.confirm(self.get_object().pk, request.user, q))

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self._need(HO)
        d = RejectIn(data=request.data)
        d.is_valid(raise_exception=True)
        return self._done(services.reject(self.get_object().pk, request.user, d.validated_data.get("reason", "")))

    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_order(self, request, pk=None):
        self._need(HO + (Role.WAREHOUSE,))
        return self._done(services.dispatch(self.get_object().pk, request.user))

    @action(detail=True, methods=["post"])
    def deliver(self, request, pk=None):
        self._need(HO + (Role.WAREHOUSE,))
        return self._done(services.mark_delivered(self.get_object().pk, request.user))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        self._need(HO)
        return self._done(services.cancel(self.get_object().pk, request.user))


class PaymentView(APIView):
    """POST /vendor-payments/ — accountant or head office records money received from a vendor."""

    permission_classes = [has_role(Role.OWNER, Role.MANAGER_HO, Role.ACCOUNTANT)]

    def post(self, request):
        d = PaymentIn(data=request.data)
        d.is_valid(raise_exception=True)
        v = d.validated_data
        entry = services.record_payment(v["vendor"], v["amount"], request.user, v["method"], v["ref"], v["note"])
        return Response(LedgerSerializer(entry).data, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([has_role(Role.OWNER, Role.MANAGER_HO, Role.ACCOUNTANT)])
def ageing_report(request):
    """GET /reports/vendor-ageing/ — who owes what, and how late."""
    rows = []
    for v in Vendor.objects.filter(is_active=True).select_related("group"):
        bal = services.balance(v.id)
        if bal == 0:
            continue
        a = services.ageing(v)
        rows.append({"vendor_id": v.id, "code": v.code, "name": v.name, "phone": v.phone, "balance": bal,
                     "credit_limit": v.credit_limit, "over_limit": bal > v.credit_limit, **a})
    rows.sort(key=lambda r: (r["d60_plus"], r["d31_60"], r["d1_30"]), reverse=True)
    totals = {k: sum(r[k] for r in rows) for k in ("balance", "current", "d1_30", "d31_60", "d60_plus")}
    return Response({"rows": rows, "totals": totals, "date": timezone.localdate()})


# ---------------------------------------------------------------- vendor portal (vendor logins only)

class PortalProducts(ListAPIView):
    """GET /portal/products/?q=napa — catalogue with MY wholesale price and what the warehouse has."""

    permission_classes = [IsVendor]
    serializer_class = ProductSerializer

    def get_queryset(self):
        qs = Product.objects.filter(is_active=True).select_related("manufacturer", "category")
        q = self.request.query_params.get("q", "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(generic_name__icontains=q) | Q(sku__iexact=q))
        today = timezone.localdate()
        main = Branch.main()
        return qs.annotate(stock=Coalesce(Sum("batches__stock__quantity", filter=Q(
            batches__stock__branch=main, batches__expiry_date__gt=today)), 0)).order_by("name")

    def list(self, request, *args, **kwargs):
        vendor = request.user.vendor_profile
        page = self.paginate_queryset(self.get_queryset())
        data = ProductSerializer(page, many=True).data
        for row, p in zip(data, page):
            row["wholesale_price"] = services.wholesale_price(vendor, p)
        return self.get_paginated_response(data)


class PortalOrders(viewsets.GenericViewSet, mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.CreateModelMixin):
    permission_classes = [IsVendor]
    serializer_class = OrderSerializer
    filterset_fields = ["status"]

    def get_queryset(self):
        return VendorOrder.objects.filter(vendor=self.request.user.vendor_profile).prefetch_related(
            "lines__product", "lines__items__batch").select_related("vendor")

    def create(self, request, *args, **kwargs):
        data = OrderIn(data=request.data)
        data.is_valid(raise_exception=True)
        o = services.place_order(request.user.vendor_profile, data.validated_data["lines"], request.user,
                                 data.validated_data["note"])
        return Response(OrderSerializer(self.get_queryset().get(pk=o.pk)).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        o = self.get_object()
        if o.status != "PLACED":
            raise PermissionDenied("Only an order that is not yet confirmed can be cancelled.")
        return Response(OrderSerializer(self.get_queryset().get(pk=services.cancel(o.pk, request.user).pk)).data)


@api_view(["GET"])
@permission_classes([IsVendor])
def portal_account(request):
    """GET /portal/account/ — my balance, limit, ageing and recent ledger."""
    v = request.user.vendor_profile
    bal = services.balance(v.id)
    return Response({
        "vendor": {"id": v.id, "code": v.code, "name": v.name, "group": v.group.name},
        "balance": bal, "credit_limit": v.credit_limit, "available_credit": max(v.credit_limit - bal, 0),
        "payment_terms_days": v.payment_terms_days, "ageing": services.ageing(v),
        "ledger": LedgerSerializer(v.ledger.all()[:50], many=True).data,
    })
