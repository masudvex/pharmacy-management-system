from django.db.models import Q
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.accounts.models import Role

from . import services
from .models import Transfer
from .serializers import ApproveIn, ReceiveIn, RejectIn, RequestIn, TransferSerializer

HO_APPROVERS = {Role.OWNER, Role.MANAGER_HO}
DISPATCHERS = {Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE}
RECEIVERS = {Role.OWNER, Role.MANAGER_HO, Role.BRANCH_MANAGER, Role.WAREHOUSE}


def _need(user, roles):
    if not (user.is_superuser or user.role in roles):
        raise PermissionDenied("Your role cannot do this step.")


class TransferViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    POST /transfers/                     branch requests stock   {lines:[{product, quantity}], note}
    POST /transfers/{id}/approve/        head office             {quantities:{line_id: qty}}
    POST /transfers/{id}/reject/         head office             {reason}
    POST /transfers/{id}/dispatch/       warehouse (FEFO pick, stock leaves sender)
    POST /transfers/{id}/receive/        receiving branch        {items:{item_id:{quantity, note}}}
    POST /transfers/{id}/cancel/         requester, before dispatch
    """

    serializer_class = TransferSerializer
    filterset_fields = ["status", "from_branch", "to_branch", "has_discrepancy"]
    search_fields = ["code"]

    def get_queryset(self):
        qs = Transfer.objects.select_related("from_branch", "to_branch", "requested_by").prefetch_related(
            "lines__product", "lines__items__batch"
        )
        user = self.request.user
        if not user.is_head_office:
            qs = qs.filter(Q(from_branch_id=user.branch_id) | Q(to_branch_id=user.branch_id))
        return qs

    def create(self, request, *args, **kwargs):
        data = RequestIn(data=request.data)
        data.is_valid(raise_exception=True)
        v = data.validated_data
        user = request.user
        to_branch = v.get("to_branch") or user.branch
        if to_branch is None:
            raise PermissionDenied("Choose the branch that needs the stock.")
        if not user.is_head_office and to_branch.id != user.branch_id:
            raise PermissionDenied("You can only request stock for your own branch.")
        t = services.request_transfer(to_branch, v["lines"], user, v.get("from_branch"), v.get("note", ""))
        return Response(TransferSerializer(t).data, status=status.HTTP_201_CREATED)

    def _done(self, t):
        return Response(TransferSerializer(self.get_queryset().get(pk=t.pk)).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        _need(request.user, HO_APPROVERS)
        data = ApproveIn(data=request.data)
        data.is_valid(raise_exception=True)
        qty = {int(k): v for k, v in data.validated_data.get("quantities", {}).items()}
        return self._done(services.approve(self.get_object().pk, request.user, qty))

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        _need(request.user, HO_APPROVERS)
        data = RejectIn(data=request.data)
        data.is_valid(raise_exception=True)
        return self._done(services.reject(self.get_object().pk, request.user, data.validated_data.get("reason", "")))

    # Named dispatch_transfer: a method called `dispatch` would override DRF's request dispatcher.
    @action(detail=True, methods=["post"], url_path="dispatch")
    def dispatch_transfer(self, request, pk=None):
        _need(request.user, DISPATCHERS)
        return self._done(services.dispatch(self.get_object().pk, request.user))

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        _need(request.user, RECEIVERS)
        t = self.get_object()
        if not request.user.is_head_office and t.to_branch_id != request.user.branch_id:
            raise PermissionDenied("Only the receiving branch can confirm receipt.")
        data = ReceiveIn(data=request.data)
        data.is_valid(raise_exception=True)
        items = {int(k): v for k, v in data.validated_data.get("items", {}).items()}
        return self._done(services.receive(t.pk, request.user, items))

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        t = self.get_object()
        if not (request.user.is_head_office or t.requested_by_id == request.user.id):
            raise PermissionDenied("Only the requester or head office can cancel.")
        return self._done(services.cancel(t.pk, request.user))
