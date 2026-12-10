from datetime import timedelta

from django.db.models import Count, Q, Sum
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.decorators import api_view
from rest_framework.response import Response

from apps.accounts.models import Branch, Role
from apps.core.permissions import has_role, visible_branch_ids
from apps.inventory.models import Stock
from apps.sales.models import SaleStatus
from apps.transfers.models import Transfer, TransferStatus

from .models import DEFAULT_SETTINGS, Setting


@api_view(["GET"])
def dashboard(request):
    """Today's figures for the dashboard. Head office sees every branch; others their own."""
    today = timezone.localdate()
    ids = visible_branch_ids(request.user)
    branches = Branch.objects.filter(is_active=True)
    if ids is not None:
        branches = branches.filter(id__in=ids)

    today_sales = Q(sales__created_at__date=today, sales__status=SaleStatus.COMPLETED)
    per_branch = list(
        branches.annotate(
            sales_total=Sum("sales__total", filter=today_sales),
            sales_count=Count("sales", filter=today_sales),
        ).values("id", "code", "name", "sales_total", "sales_count")
    )
    for row in per_branch:
        row["sales_total"] = row["sales_total"] or 0

    stock = Stock.objects.filter(quantity__gt=0)
    transfers = Transfer.objects.all()
    if ids is not None:
        stock = stock.filter(branch_id__in=ids)
        transfers = transfers.filter(Q(from_branch_id__in=ids) | Q(to_branch_id__in=ids))

    return Response(
        {
            "date": today,
            "branches": per_branch,
            "sales_total": sum(r["sales_total"] for r in per_branch),
            "sales_count": sum(r["sales_count"] for r in per_branch),
            "expired_batches": stock.filter(batch__expiry_date__lte=today).count(),
            "expiring_30_days": stock.filter(
                batch__expiry_date__gt=today, batch__expiry_date__lte=today + timedelta(days=30)
            ).count(),
            "transfers_waiting": {
                s: transfers.filter(status=s).count()
                for s in (TransferStatus.REQUESTED, TransferStatus.APPROVED, TransferStatus.DISPATCHED)
            },
        }
    )


class SettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = Setting
        fields = ["id", "key", "value", "description", "updated_at"]


class SettingViewSet(viewsets.ModelViewSet):
    """Business settings (return days, deduction %, discount limits). Owner only."""

    queryset = Setting.objects.all().order_by("key")
    serializer_class = SettingSerializer
    permission_classes = [has_role(Role.OWNER)]
    pagination_class = None

    def list(self, request, *args, **kwargs):
        saved = {s.key: s for s in self.get_queryset()}
        rows = []
        for key, default in DEFAULT_SETTINGS.items():
            if key in saved:
                rows.append(SettingSerializer(saved[key]).data)
            else:
                rows.append({"id": None, "key": key, "value": default, "description": "default", "updated_at": None})
        return Response(rows)
