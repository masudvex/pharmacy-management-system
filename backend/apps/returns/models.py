from django.conf import settings
from django.db import models

from apps.accounts.models import Branch
from apps.catalog.models import Product
from apps.inventory.models import Batch


class Source(models.TextChoices):
    ONLINE = "ONLINE", "Online order"
    COUNTER = "COUNTER", "Counter sale"
    VENDOR = "VENDOR", "Vendor order"


class ReturnStatus(models.TextChoices):
    REQUESTED = "REQUESTED", "Requested"
    APPROVED = "APPROVED", "Approved - send items back"
    REJECTED = "REJECTED", "Rejected"
    COMPLETED = "COMPLETED", "Completed"
    CANCELLED = "CANCELLED", "Cancelled"


class Condition(models.TextChoices):
    RESELLABLE = "RESELLABLE", "Good - back to stock"
    DAMAGED = "DAMAGED", "Damaged - write off"
    EXPIRED = "EXPIRED", "Expired - write off"
    NOT_ACCEPTED = "NOT_ACCEPTED", "Not accepted - no refund"


class ReturnRequest(models.Model):
    code = models.CharField(max_length=40, unique=True)
    source = models.CharField(max_length=8, choices=Source.choices)
    online_order = models.ForeignKey("online.OnlineOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    sale = models.ForeignKey("sales.Sale", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    vendor_order = models.ForeignKey("vendors.VendorOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    customer = models.ForeignKey("online.Customer", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    vendor = models.ForeignKey("vendors.Vendor", null=True, blank=True, on_delete=models.PROTECT, related_name="returns")
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, help_text="Branch the goods come back to")

    status = models.CharField(max_length=10, choices=ReturnStatus.choices, default=ReturnStatus.REQUESTED, db_index=True)
    reason = models.CharField(max_length=255)
    staff_note = models.CharField(max_length=255, blank=True)

    window_ends_at = models.DateTimeField()
    deduction_pct = models.DecimalField(max_digits=5, decimal_places=2)
    gross_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    deduction_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class ReturnLine(models.Model):
    request = models.ForeignKey(ReturnRequest, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    condition = models.CharField(max_length=12, choices=Condition.choices, blank=True)
    # exactly one of these points at what is being returned
    sale_line = models.ForeignKey("sales.SaleLine", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    online_item = models.ForeignKey("online.OnlineOrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    vendor_item = models.ForeignKey("vendors.VendorOrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="+")


class RefundMethod(models.TextChoices):
    GATEWAY = "GATEWAY", "Back to bKash / card"
    CASH = "CASH", "Cash"
    WALLET = "WALLET", "Store wallet"
    CREDIT_NOTE = "CREDIT_NOTE", "Credit note on vendor account"


class Refund(models.Model):
    """Money owed back to someone. The accountant pays PENDING ones and marks them done."""

    return_request = models.ForeignKey(ReturnRequest, null=True, blank=True, on_delete=models.PROTECT, related_name="refunds")
    online_order = models.ForeignKey("online.OnlineOrder", null=True, blank=True, on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    method = models.CharField(max_length=12, choices=RefundMethod.choices)
    done = models.BooleanField(default=False)
    to_name = models.CharField(max_length=150, blank=True)
    to_phone = models.CharField(max_length=20, blank=True)
    reference = models.CharField(max_length=80, blank=True)
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["done", "-created_at"]
