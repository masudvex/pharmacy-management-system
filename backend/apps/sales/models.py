from django.conf import settings
from django.db import models

from apps.accounts.models import Branch
from apps.catalog.models import Product
from apps.inventory.models import Batch


class PaymentMethod(models.TextChoices):
    CASH = "CASH", "Cash"
    CARD = "CARD", "Card"
    BKASH = "BKASH", "bKash"
    NAGAD = "NAGAD", "Nagad"


class SaleStatus(models.TextChoices):
    COMPLETED = "COMPLETED", "Completed"
    VOIDED = "VOIDED", "Voided"


class Sale(models.Model):
    """A counter (POS) sale at a branch."""

    invoice_no = models.CharField(max_length=40, unique=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="sales")
    cashier = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="sales")
    customer_name = models.CharField(max_length=120, blank=True)
    customer_phone = models.CharField(max_length=20, blank=True, db_index=True)

    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2)
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2)
    change_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_method = models.CharField(max_length=10, choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    payment_ref = models.CharField(max_length=80, blank=True, help_text="Card slip / bKash / Nagad transaction ID")

    status = models.CharField(max_length=10, choices=SaleStatus.choices, default=SaleStatus.COMPLETED, db_index=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    void_reason = models.CharField(max_length=255, blank=True)

    # Offline billing: the till made this sale without internet and sent it later.
    client_uuid = models.UUIDField(null=True, blank=True, unique=True,
                                   help_text="Made by the till. Sending the same sale twice never bills it twice.")
    is_offline = models.BooleanField(default=False)
    offline_ref = models.CharField(max_length=40, blank=True, help_text="Temporary receipt number printed while offline")

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["branch", "created_at"])]

    def __str__(self):
        return self.invoice_no


class SaleLine(models.Model):
    """One batch of one product on a sale. A cart item can become several lines (FEFO split)."""

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, help_text="Batch cost, for profit reports")
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    returned_quantity = models.PositiveIntegerField(default=0, help_text="Filled by the returns module (Phase 3)")
