from django.conf import settings
from django.db import models

from apps.accounts.models import Branch
from apps.catalog.models import Product
from apps.inventory.models import Batch


class TransferStatus(models.TextChoices):
    REQUESTED = "REQUESTED", "Requested"
    APPROVED = "APPROVED", "Approved"
    DISPATCHED = "DISPATCHED", "Dispatched"
    RECEIVED = "RECEIVED", "Received"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class Transfer(models.Model):
    """Stock moving from one branch to another (normally main branch -> retail branch).

    Flow: REQUESTED -> APPROVED -> DISPATCHED -> RECEIVED
          (REJECTED by head office, or CANCELLED by the requester before dispatch)
    """

    code = models.CharField(max_length=30, unique=True)
    from_branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="transfers_out")
    to_branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="transfers_in")
    status = models.CharField(max_length=12, choices=TransferStatus.choices, default=TransferStatus.REQUESTED, db_index=True)
    note = models.CharField(max_length=255, blank=True)

    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    dispatched_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    received_at = models.DateTimeField(null=True, blank=True)

    has_discrepancy = models.BooleanField(default=False, help_text="Received quantity differed from sent")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.code


class TransferLine(models.Model):
    """What was asked for and approved, per product."""

    transfer = models.ForeignKey(Transfer, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    qty_requested = models.PositiveIntegerField()
    qty_approved = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["transfer", "product"], name="one_line_per_product")]


class TransferItem(models.Model):
    """What actually left the warehouse, per batch (FEFO), and what arrived."""

    line = models.ForeignKey(TransferLine, on_delete=models.CASCADE, related_name="items")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    qty_sent = models.PositiveIntegerField()
    qty_received = models.PositiveIntegerField(null=True, blank=True)
    receive_note = models.CharField(max_length=255, blank=True)
