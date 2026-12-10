from datetime import timedelta

from celery import shared_task
from django.db.models import F, Q, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.accounts.models import Branch
from apps.catalog.models import Product
from apps.core.models import Setting
from apps.core.realtime import HEADOFFICE, _send, branch_group

from .models import Stock


@shared_task
def expiry_scan():
    """Nightly: tell each branch and head office how much stock is expired or close to it.

    Expired stock is already blocked from sale by the FEFO query (expiry_date > today);
    this task makes sure people see it and write it off.
    """
    today = timezone.localdate()
    windows = sorted(Setting.get("expiry_alert_days", [90, 60, 30]))
    for branch in Branch.objects.filter(is_active=True):
        rows = Stock.objects.filter(branch=branch, quantity__gt=0)
        summary = {
            "expired": rows.filter(batch__expiry_date__lte=today).count(),
            **{
                f"within_{d}_days": rows.filter(
                    batch__expiry_date__gt=today, batch__expiry_date__lte=today + timedelta(days=d)
                ).count()
                for d in windows
            },
        }
        if any(summary.values()):
            _send(
                [branch_group(branch.id), HEADOFFICE],
                "alert.expiry",
                {"branch_id": branch.id, "branch_code": branch.code, **summary},
            )


@shared_task
def low_stock_scan():
    """Hourly: products at or below their reorder level, per branch."""
    today = timezone.localdate()
    for branch in Branch.objects.filter(is_active=True, is_main=False):
        in_branch = Q(batches__stock__branch=branch, batches__expiry_date__gt=today)
        low = list(
            Product.objects.filter(is_active=True, reorder_level__gt=0)
            .annotate(quantity=Coalesce(Sum("batches__stock__quantity", filter=in_branch), 0))
            .filter(quantity__lte=F("reorder_level"))
            .values("id", "name", "quantity", "reorder_level")[:200]
        )
        if low:
            _send(
                [branch_group(branch.id), HEADOFFICE],
                "alert.low_stock",
                {"branch_id": branch.id, "branch_code": branch.code, "count": len(low), "items": low[:20]},
            )
