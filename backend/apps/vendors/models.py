from django.conf import settings
from django.db import models

from apps.catalog.models import Product
from apps.inventory.models import Batch


class VendorGroup(models.Model):
    """Wholesale price tier: discount off MRP (e.g. Gold 18%, Silver 14%)."""

    name = models.CharField(max_length=60, unique=True)
    discount_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    return_deduction_pct = models.DecimalField(max_digits=5, decimal_places=2, default=0,
                                               help_text="Deduction on vendor returns (Phase 3)")

    def __str__(self):
        return self.name


class GroupPrice(models.Model):
    """Optional fixed wholesale price for one product in one group (overrides the discount)."""

    group = models.ForeignKey(VendorGroup, on_delete=models.CASCADE, related_name="prices")
    product = models.ForeignKey(Product, on_delete=models.CASCADE)
    price = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["group", "product"], name="one_price_per_group_product")]


class Vendor(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=150)
    owner_name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    group = models.ForeignKey(VendorGroup, on_delete=models.PROTECT, related_name="vendors")
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="vendor_profile", help_text="Login for the vendor portal")
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_terms_days = models.PositiveIntegerField(default=30)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class EntryType(models.TextChoices):
    INVOICE = "INVOICE", "Invoice"
    PAYMENT = "PAYMENT", "Payment"
    CREDIT_NOTE = "CREDIT_NOTE", "Credit note (return)"
    OPENING = "OPENING", "Opening balance"
    ADJUSTMENT = "ADJUSTMENT", "Adjustment"


class LedgerEntry(models.Model):
    """Append-only vendor account. amount > 0 increases what the vendor owes; < 0 reduces it."""

    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="ledger")
    entry_type = models.CharField(max_length=12, choices=EntryType.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    balance_after = models.DecimalField(max_digits=12, decimal_places=2)
    due_date = models.DateField(null=True, blank=True, help_text="For invoices: when payment is due")
    ref = models.CharField(max_length=60, blank=True)
    note = models.CharField(max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class OrderStatus(models.TextChoices):
    PLACED = "PLACED", "Placed"
    CONFIRMED = "CONFIRMED", "Confirmed"
    DISPATCHED = "DISPATCHED", "Dispatched"
    DELIVERED = "DELIVERED", "Delivered"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class VendorOrder(models.Model):
    code = models.CharField(max_length=40, unique=True)
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=12, choices=OrderStatus.choices, default=OrderStatus.PLACED, db_index=True)
    note = models.CharField(max_length=255, blank=True)
    over_credit_limit = models.BooleanField(default=False)
    total = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Invoice total once dispatched")
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    dispatched_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    dispatched_at = models.DateTimeField(null=True, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class VendorOrderLine(models.Model):
    order = models.ForeignKey(VendorOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    qty_requested = models.PositiveIntegerField()
    qty_approved = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "product"], name="one_vendor_line_per_product")]


class VendorOrderItem(models.Model):
    """Batch actually packed (FEFO) for a line."""

    line = models.ForeignKey(VendorOrderLine, on_delete=models.CASCADE, related_name="items")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    returned_quantity = models.PositiveIntegerField(default=0)
