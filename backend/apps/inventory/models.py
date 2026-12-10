from django.conf import settings
from django.db import models

from apps.accounts.models import Branch
from apps.catalog.models import Product


class Batch(models.Model):
    """One manufacturer batch / lot of a product, with its own expiry and cost."""

    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="batches")
    batch_no = models.CharField(max_length=60)
    expiry_date = models.DateField(db_index=True)
    cost_price = models.DecimalField(max_digits=12, decimal_places=2, help_text="Purchase cost per unit")
    mrp = models.DecimalField(max_digits=12, decimal_places=2, help_text="Retail price per unit for this batch")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["expiry_date"]
        constraints = [
            models.UniqueConstraint(fields=["product", "batch_no"], name="unique_batch_per_product")
        ]

    def __str__(self):
        return f"{self.product} / {self.batch_no} (exp {self.expiry_date})"


class Stock(models.Model):
    """Quantity of one batch held at one branch. Never edited directly: use services.py."""

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name="stock")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT, related_name="stock")
    quantity = models.IntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["branch", "batch"], name="unique_stock_row"),
            models.CheckConstraint(condition=models.Q(quantity__gte=0), name="stock_never_negative"),
        ]
        indexes = [models.Index(fields=["branch", "batch"])]

    def __str__(self):
        return f"{self.branch.code}: {self.batch} = {self.quantity}"


class Reason(models.TextChoices):
    PURCHASE = "PURCHASE", "Purchase received"
    SALE = "SALE", "Sale"
    SALE_VOID = "SALE_VOID", "Sale voided"
    TRANSFER_OUT = "TRANSFER_OUT", "Transfer out"
    TRANSFER_IN = "TRANSFER_IN", "Transfer in"
    ADJUST_PLUS = "ADJUST_PLUS", "Adjustment (+)"
    ADJUST_MINUS = "ADJUST_MINUS", "Adjustment (-)"
    DAMAGED = "DAMAGED", "Damaged"
    EXPIRED = "EXPIRED", "Expired write-off"
    RETURN_IN = "RETURN_IN", "Customer / vendor return"
    VENDOR_SALE = "VENDOR_SALE", "Vendor (wholesale) order"
    VENDOR_SALE_VOID = "VENDOR_SALE_VOID", "Vendor order cancelled"
    ONLINE_SALE = "ONLINE_SALE", "Online order"
    ONLINE_VOID = "ONLINE_VOID", "Online order cancelled"


class StockLedger(models.Model):
    """Append-only history of every stock movement. Used for audits and reports."""

    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    change = models.IntegerField()
    balance_after = models.IntegerField()
    reason = models.CharField(max_length=20, choices=Reason.choices)
    ref_type = models.CharField(max_length=30, blank=True)
    ref_id = models.CharField(max_length=40, blank=True)
    note = models.CharField(max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["branch", "product", "created_at"]),
            models.Index(fields=["ref_type", "ref_id"]),
        ]


class GoodsReceipt(models.Model):
    """Stock received from a supplier into a branch (normally the main branch)."""

    code = models.CharField(max_length=30, unique=True)
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT)
    supplier_name = models.CharField(max_length=150)
    supplier_invoice_no = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=255, blank=True)
    received_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.code


class GoodsReceiptLine(models.Model):
    receipt = models.ForeignKey(GoodsReceipt, on_delete=models.CASCADE, related_name="lines")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    cost_price = models.DecimalField(max_digits=12, decimal_places=2)
