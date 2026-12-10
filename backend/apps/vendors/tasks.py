from celery import shared_task
from django.utils import timezone

from apps.core.realtime import HEADOFFICE, _send, vendor_group

from . import services
from .models import Vendor


@shared_task
def overdue_scan():
    """Morning: tell head office (and the vendor) about money that is past due."""
    for v in Vendor.objects.filter(is_active=True):
        a = services.ageing(v)
        overdue = a["d1_30"] + a["d31_60"] + a["d60_plus"]
        if overdue > 0:
            payload = {"vendor_id": v.id, "vendor_name": v.name, "overdue": overdue, "date": timezone.localdate()}
            _send([HEADOFFICE, vendor_group(v.id)], "alert.vendor_overdue", payload)
