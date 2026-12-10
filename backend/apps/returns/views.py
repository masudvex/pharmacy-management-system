from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import Role
from apps.core.exceptions import BusinessError
from apps.core.permissions import has_role

from . import services
from .models import Refund, ReturnRequest, Source
from .serializers import CompleteIn, RefundSerializer, ReturnSerializer, StaffReturnIn

HANDLERS = (Role.OWNER, Role.MANAGER_HO, Role.BRANCH_MANAGER)


def _find(source, ref):
    from apps.online.models import OnlineOrder
    from apps.sales.models import Sale
    from apps.vendors.models import VendorOrder
    model, field = {"ONLINE": (OnlineOrder, "code"), "COUNTER": (Sale, "invoice_no"), "VENDOR": (VendorOrder, "code")}[source]
    obj = model.objects.filter(**{field: ref.strip()}).first()
    if not obj:
        raise BusinessError("No such order or invoice. Check the number.")
    return obj


def _find_for(user, source, ref):
    obj = _find(source, ref)
    if source == "COUNTER" and not user.is_head_office and obj.branch_id != user.branch_id:
        raise PermissionDenied("This sale was made at another branch.")
    return obj


class ReturnViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    POST /returns/                    staff starts a return from an invoice / order number
    POST /returns/{id}/approve|reject|complete/
    GET  /returns/policy/?source=VENDOR   what the rules are
    """

    serializer_class = ReturnSerializer
    filterset_fields = ["status", "source"]
    search_fields = ["code", "sale__invoice_no", "online_order__code", "vendor_order__code"]

    def get_queryset(self):
        qs = ReturnRequest.objects.select_related("customer", "vendor", "sale", "online_order", "vendor_order").prefetch_related("lines__product", "lines__batch")
        u = self.request.user
        if u.is_head_office or u.role in (Role.RIDER,):
            return qs if u.is_head_office else qs.none()
        return qs.filter(branch_id=u.branch_id)

    def _need(self):
        u = self.request.user
        if not (u.is_superuser or u.role in HANDLERS):
            raise PermissionDenied("Only a manager can handle returns.")

    def _done(self, rr):
        return Response(ReturnSerializer(self.get_queryset().get(pk=rr.pk)).data)

    def create(self, request):
        self._need()
        d = StaffReturnIn(data=request.data)
        d.is_valid(raise_exception=True)
        v = d.validated_data
        lines = [{"item": int(l["item"]), "quantity": int(l["quantity"])} for l in v["lines"]]
        rr = services.create_return(v["source"], _find_for(request.user, v["source"], v["ref"]), lines, request.user, v["reason"])
        return Response(ReturnSerializer(rr).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=["get"])
    def lookup(self, request):
        """GET /returns/lookup/?source=COUNTER&ref=INV-DHN-... — the items on an invoice, with what is still returnable."""
        self._need()
        source, obj = request.query_params.get("source", ""), None
        if source not in Source.values:
            raise BusinessError("Choose where the sale came from.")
        obj = _find_for(request.user, source, request.query_params.get("ref", ""))
        items, base, branch, customer, vendor = services._source_items(source, obj)
        days, pct = services.policy(source, vendor)
        return Response({"ref": request.query_params["ref"], "days": days, "deduction_pct": pct,
                         "window_ends_at": base + services.timedelta(days=days),
                         "items": [{"item": i.id, "product": str(p), "batch_no": i.batch.batch_no, "quantity": i.quantity,
                                    "returned": i.returned_quantity, "unit_price": price, "returnable": p.is_returnable}
                                   for i, p, price in items]})

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        self._need()
        return self._done(services.approve(self.get_object().pk, request.user, request.data.get("note", "")))

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        self._need()
        return self._done(services.reject(self.get_object().pk, request.user, request.data.get("reason", "")))

    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        self._need()
        d = CompleteIn(data=request.data)
        d.is_valid(raise_exception=True)
        cond = {int(k): v for k, v in d.validated_data["conditions"].items()}
        return self._done(services.complete(self.get_object().pk, request.user, cond, d.validated_data["to_wallet"]))


class RefundViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Money to pay back. Accountant pays and marks done."""

    serializer_class = RefundSerializer
    permission_classes = [has_role(Role.OWNER, Role.MANAGER_HO, Role.ACCOUNTANT)]
    queryset = Refund.objects.select_related("return_request", "online_order")
    filterset_fields = ["done", "method"]

    @action(detail=True, methods=["post"])
    def paid(self, request, pk=None):
        r = services.mark_refund_done(int(pk), request.user, request.data.get("reference", ""))
        return Response(RefundSerializer(r).data)
