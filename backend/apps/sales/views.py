from django.db import IntegrityError
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.core.permissions import scope_to_branch

from . import services
from .models import Sale
from .serializers import SaleIn, SaleSerializer, VoidIn


class SaleViewSet(mixins.CreateModelMixin, viewsets.ReadOnlyModelViewSet):
    """
    POST /sales/              bill a cart at the cashier's branch
    GET  /sales/?branch=&status=&created_at__date=2026-12-09
    POST /sales/{id}/void/    manager cancels a same-day sale {reason}
    """

    serializer_class = SaleSerializer
    filterset_fields = {"branch": ["exact"], "status": ["exact"], "payment_method": ["exact"],
                        "created_at": ["date", "gte", "lte"]}
    search_fields = ["invoice_no", "customer_phone", "customer_name"]

    def get_queryset(self):
        qs = Sale.objects.select_related("branch", "cashier").prefetch_related("lines__product", "lines__batch")
        return scope_to_branch(qs, self.request.user)

    def create(self, request, *args, **kwargs):
        user = request.user
        if not user.branch_id:
            raise PermissionDenied("Your login is not linked to a branch, so you cannot bill.")
        data = SaleIn(data=request.data)
        data.is_valid(raise_exception=True)
        uid = data.validated_data.get("client_uuid")
        if uid:
            # Same sale sent again (flaky network, retry): return the bill we already made.
            old = Sale.objects.filter(client_uuid=uid).first()
            if old:
                if old.branch_id != user.branch_id:
                    raise PermissionDenied("This sale belongs to another branch.")
                return Response(SaleSerializer(self.get_queryset().get(pk=old.pk)).data, status=status.HTTP_200_OK)
        try:
            sale = services.create_sale(branch=user.branch, cashier=user, **data.validated_data)
        except IntegrityError:
            # two copies arrived at the same moment; the other one won
            old = Sale.objects.filter(client_uuid=uid).first()
            if not old:
                raise
            return Response(SaleSerializer(self.get_queryset().get(pk=old.pk)).data, status=status.HTTP_200_OK)
        return Response(SaleSerializer(self.get_queryset().get(pk=sale.pk)).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"])
    def void(self, request, pk=None):
        data = VoidIn(data=request.data)
        data.is_valid(raise_exception=True)
        sale = services.void_sale(self.get_object().pk, request.user, data.validated_data["reason"])
        return Response(SaleSerializer(self.get_queryset().get(pk=sale.pk)).data)
