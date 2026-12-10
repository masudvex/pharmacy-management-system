from django.conf import settings
from django.db.models import Min, Q, Sum
from django.db.models.functions import Coalesce
from django.http import FileResponse, Http404, HttpResponseRedirect
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes, throttle_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.generics import ListAPIView
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework.views import APIView

from apps.accounts.models import Branch, Role, User
from apps.catalog.models import Product
from apps.core.exceptions import BusinessError
from apps.core.permissions import IsCustomer, IsStaffMember, ReadOnlyOrRoles, has_role

from . import gateways, services
from .models import Customer, OnlineOrder, Payment
from .serializers import (CheckoutIn, CustomerSerializer, OrderSerializer, RegisterIn, ReturnIn,
                          ShopProductSerializer)

class IsStaffOrRider(IsStaffMember):
    """Pharmacy staff, plus delivery riders (who only ever see their own deliveries)."""

    def has_permission(self, request, view):
        u = request.user
        return bool(u and u.is_authenticated and (u.role == Role.RIDER or super().has_permission(request, view)))


OPS = (Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE)          # run the online order queue
PHARMACIST = (Role.OWNER, Role.MANAGER_HO, Role.BRANCH_MANAGER, Role.CASHIER)  # check prescriptions


class RegisterThrottle(AnonRateThrottle):
    rate = "10/hour"


@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([RegisterThrottle])
def register(request):
    d = RegisterIn(data=request.data)
    d.is_valid(raise_exception=True)
    v = d.validated_data
    user = User(username=v["phone"], role=Role.CUSTOMER, first_name=v["name"][:150])
    user.set_password(v["password"])
    user.save()
    Customer.objects.create(user=user, name=v["name"], phone=v["phone"], address=v["address"])
    return Response({"detail": "Account created. You can log in now."}, status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([AllowAny])
def shop_config(request):
    from apps.core.models import Setting
    return Response({
        "payment_methods": gateways.available_methods(),
        "mock_payments": gateways.is_mock(),
        "delivery_fee": Setting.get("delivery_fee", settings.DELIVERY_FEE),
        "free_delivery_above": Setting.get("free_delivery_above", settings.FREE_DELIVERY_ABOVE),
        "return_days": Setting.get("customer_return_days", 3),
        "return_deduction_pct": Setting.get("customer_return_deduction_pct", 10),
    })


class ShopProducts(ListAPIView):
    """Public catalogue. Shows 'in stock' (capped at 50) rather than exact warehouse numbers."""

    permission_classes = [AllowAny]
    authentication_classes = []
    serializer_class = ShopProductSerializer
    filterset_fields = ["category", "form", "is_rx"]

    def get_queryset(self):
        qs = Product.objects.filter(is_active=True).select_related("manufacturer")
        q = self.request.query_params.get("q", "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(generic_name__icontains=q))
        today = timezone.localdate()
        qs = qs.annotate(raw=Coalesce(Sum("batches__stock__quantity", filter=Q(
            batches__stock__branch=Branch.main(), batches__expiry_date__gt=today)), 0))
        return qs.order_by("name")

    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.get_queryset())
        for p in page:
            p.in_stock = min(p.raw, 50)
        return self.get_paginated_response(ShopProductSerializer(page, many=True).data)


@api_view(["GET"])
@permission_classes([IsCustomer])
def shop_profile(request):
    return Response(CustomerSerializer(request.user.customer_profile).data)


class ShopOrders(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    permission_classes = [IsCustomer]
    serializer_class = OrderSerializer
    parser_classes = [JSONParser, MultiPartParser, FormParser]

    def get_queryset(self):
        return OnlineOrder.objects.filter(customer=self.request.user.customer_profile).select_related("customer", "rider").prefetch_related("lines__product", "lines__items__batch")

    def create(self, request):
        d = CheckoutIn(data=request.data)
        d.is_valid(raise_exception=True)
        v = d.validated_data
        order = services.create_order(
            request.user.customer_profile, v["lines"],
            {"name": v["ship_name"], "phone": v["ship_phone"], "address": v["ship_address"]},
            v["payment_method"], v["use_wallet"], v.get("prescription"), v["note"])
        data = OrderSerializer(self.get_queryset().get(pk=order.pk)).data
        out = {"order": data, "redirect_url": None}
        if order.status == "PENDING_PAYMENT":
            try:
                out["redirect_url"] = services.start_payment(order.pk)[0]
            except BusinessError as e:  # gateway down: keep the order, customer can retry from My orders
                out["payment_error"] = e.message
        return Response(out, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def pay(self, request, pk=None):
        """Retry payment of an order still waiting for it."""
        order = self.get_object()
        return Response({"redirect_url": services.start_payment(order.pk)[0]})

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if order.status not in ("PENDING_PAYMENT", "PLACED"):
            raise PermissionDenied("Please call us to cancel an order that is already being prepared.")
        services.cancel(order.pk, request.user, "Cancelled by customer")
        return Response(OrderSerializer(self.get_queryset().get(pk=order.pk)).data)

    @action(detail=True, methods=["post"], url_path="return")
    def return_request(self, request, pk=None):
        from apps.returns import services as rsv
        from apps.returns.models import Source
        from apps.returns.serializers import ReturnSerializer
        d = ReturnIn(data=request.data)
        d.is_valid(raise_exception=True)
        rr = rsv.create_return(Source.ONLINE, self.get_object(), d.validated_data["lines"], request.user, d.validated_data["reason"])
        return Response(ReturnSerializer(rr).data, status=status.HTTP_201_CREATED)


class ShopReturns(mixins.ListModelMixin, viewsets.GenericViewSet):
    """The customer's own return requests."""

    permission_classes = [IsCustomer]

    def get_serializer_class(self):
        from apps.returns.serializers import ReturnSerializer
        return ReturnSerializer

    def get_queryset(self):
        from apps.returns.models import ReturnRequest
        return ReturnRequest.objects.filter(customer=self.request.user.customer_profile).prefetch_related("lines__product", "lines__batch").select_related("online_order")

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        from apps.returns import services as rsv
        rr = rsv.cancel_by_requester(self.get_object().pk, request.user)
        return Response(self.get_serializer(rr).data)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def prescription_file(request, pk):
    """Prescriptions are private: only the customer who uploaded it and pharmacy staff may open it."""
    o = OnlineOrder.objects.filter(pk=pk).first()
    u = request.user
    if not o or not o.prescription:
        raise Http404
    own = u.role == Role.CUSTOMER and getattr(u, "customer_profile", None) and o.customer_id == u.customer_profile.id
    staff = u.role not in (Role.CUSTOMER, Role.VENDOR) and u.role != Role.RIDER
    if not (own or staff):
        raise PermissionDenied()
    return FileResponse(o.prescription.open("rb"))


# ------------------------------------------------------------------ gateway callbacks (no login: the gateway calls these)
def _finish(request, gateway, tran_id, params):
    pay = Payment.objects.filter(tran_id=tran_id).select_related("order").first()
    if not pay:
        return HttpResponseRedirect(f"{settings.PUBLIC_URL}/shop/orders")
    try:
        ok, ref, raw = gateways.verify(gateway, pay, params)
    except BusinessError:
        ok, ref, raw = False, "", {}
    order = services.settle_payment(tran_id, ok, ref, raw)
    return HttpResponseRedirect(f"{settings.PUBLIC_URL}/shop/orders?order={order.code}&paid={1 if ok else 0}")


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
@throttle_classes([])
def callback_ssl(request, result):
    params = {**request.query_params.dict(), **request.data.dict()} if hasattr(request.data, "dict") else request.query_params.dict()
    tran_id = params.get("tran_id", "")
    if result in ("fail", "cancel"):
        pay = Payment.objects.filter(tran_id=tran_id).first()
        if pay:
            services.settle_payment(tran_id, False)
        return HttpResponseRedirect(f"{settings.PUBLIC_URL}/shop/orders?paid=0")
    return _finish(request, "sslcommerz", tran_id, params)


@api_view(["GET"])
@permission_classes([AllowAny])
def callback_bkash(request):
    params = request.query_params.dict()
    pay = Payment.objects.filter(gateway_ref=params.get("paymentID", "")).first()
    return _finish(request, "bkash", pay.tran_id if pay else "", params)


@api_view(["POST"])
@permission_classes([AllowAny])
def mock_complete(request):
    """Test-only pay page. Disabled when PAYMENT_GATEWAY_MODE=live."""
    if not gateways.is_mock():
        raise Http404
    tran_id = request.data.get("tran_id", "")
    ok = request.data.get("result") == "success"
    order = services.settle_payment(tran_id, ok, f"MOCK-{tran_id}")
    return Response({"order": order.code, "paid": ok})


# ------------------------------------------------------------------ staff
class OnlineOrderViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff queue. Riders only see (and can only complete) the deliveries assigned to them."""

    serializer_class = OrderSerializer
    permission_classes = [IsStaffOrRider]
    filterset_fields = ["status", "payment_status", "rx_status", "rider"]
    search_fields = ["code", "ship_phone", "ship_name"]

    def get_queryset(self):
        qs = OnlineOrder.objects.select_related("customer", "rider").prefetch_related("lines__product", "lines__items__batch")
        u = self.request.user
        if u.role == Role.RIDER:
            return qs.filter(rider=u)
        if u.role in (Role.ACCOUNTANT,) or u.is_head_office or u.role in PHARMACIST:
            return qs
        return qs.none()

    def _need(self, roles):
        u = self.request.user
        if not (u.is_superuser or u.role in roles):
            raise PermissionDenied("Your role cannot do this step.")

    def _done(self, o):
        return Response(OrderSerializer(self.get_queryset().model.objects.select_related("customer", "rider").prefetch_related("lines__product", "lines__items__batch").get(pk=o.pk)).data)

    @action(detail=True, methods=["post"], url_path="rx-approve")
    def rx_approve(self, request, pk=None):
        self._need(PHARMACIST)
        return self._done(services.approve_rx(self.get_object().pk, request.user, request.data.get("note", "")))

    @action(detail=True, methods=["post"], url_path="rx-reject")
    def rx_reject(self, request, pk=None):
        self._need(PHARMACIST)
        return self._done(services.reject_rx(self.get_object().pk, request.user, request.data.get("note", "")))

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        self._need(OPS)
        return self._done(services.confirm(self.get_object().pk, request.user))

    @action(detail=True, methods=["post"])
    def pack(self, request, pk=None):
        self._need(OPS)
        return self._done(services.pack(self.get_object().pk, request.user))

    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_order(self, request, pk=None):
        self._need(OPS)
        rider = User.objects.filter(pk=request.data.get("rider"), role=Role.RIDER, is_active=True).first()
        if not rider:
            raise BusinessError("Choose a delivery rider.")
        return self._done(services.dispatch(self.get_object().pk, request.user, rider))

    @action(detail=True, methods=["post"])
    def deliver(self, request, pk=None):
        self._need(OPS + (Role.RIDER,))
        return self._done(services.deliver(self.get_object().pk, request.user, request.data.get("cash_collected")))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        self._need(OPS)
        return self._done(services.cancel(self.get_object().pk, request.user, request.data.get("reason", "Cancelled by staff"),
                                          failed=bool(request.data.get("failed"))))


@api_view(["GET"])
@permission_classes([has_role(Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE)])
def riders(request):
    return Response(list(User.objects.filter(role=Role.RIDER, is_active=True).values("id", "first_name", "username", "phone")))
