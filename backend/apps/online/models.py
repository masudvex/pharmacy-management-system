from django.conf import settings
from django.db import models

from apps.catalog.models import Product
from apps.inventory.models import Batch


class Customer(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="customer_profile")
    name = models.CharField(max_length=120)
    phone = models.CharField(max_length=20, unique=True)
    address = models.TextField(blank=True)
    wallet_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Store credit from returns")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name} {self.phone}"


class PayMethod(models.TextChoices):
    COD = "COD", "Cash on delivery"
    BKASH = "BKASH", "bKash"
    NAGAD = "NAGAD", "Nagad"
    CARD = "CARD", "Card / other (SSLCommerz)"


class PayStatus(models.TextChoices):
    UNPAID = "UNPAID", "Unpaid"
    PAID = "PAID", "Paid"
    FAILED = "FAILED", "Failed"
    REFUNDED = "REFUNDED", "Refunded"


class OrderStatus(models.TextChoices):
    PENDING_PAYMENT = "PENDING_PAYMENT", "Waiting for payment"
    PLACED = "PLACED", "Placed"
    CONFIRMED = "CONFIRMED", "Confirmed"
    PACKED = "PACKED", "Packed"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY", "Out for delivery"
    DELIVERED = "DELIVERED", "Delivered"
    CANCELLED = "CANCELLED", "Cancelled"
    FAILED = "FAILED", "Failed / returned to us"


class RxStatus(models.TextChoices):
    NOT_NEEDED = "NOT_NEEDED", "Not needed"
    PENDING = "PENDING", "Waiting for pharmacist"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"


class OnlineOrder(models.Model):
    code = models.CharField(max_length=40, unique=True)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    status = models.CharField(max_length=20, choices=OrderStatus.choices, default=OrderStatus.PLACED, db_index=True)

    ship_name = models.CharField(max_length=120)
    ship_phone = models.CharField(max_length=20)
    ship_address = models.TextField()
    note = models.CharField(max_length=255, blank=True)

    subtotal = models.DecimalField(max_digits=12, decimal_places=2)
    delivery_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    wallet_used = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=12, decimal_places=2, help_text="subtotal + delivery fee")

    payment_method = models.CharField(max_length=6, choices=PayMethod.choices)
    payment_status = models.CharField(max_length=10, choices=PayStatus.choices, default=PayStatus.UNPAID)

    rx_status = models.CharField(max_length=12, choices=RxStatus.choices, default=RxStatus.NOT_NEEDED)
    prescription = models.FileField(upload_to="prescriptions/%Y/%m/", null=True, blank=True)
    rx_note = models.CharField(max_length=255, blank=True)

    rider = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="deliveries")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    delivered_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.code

    @property
    def amount_due_on_delivery(self):
        if self.payment_method == PayMethod.COD and self.payment_status != PayStatus.PAID:
            return self.total - self.wallet_used
        return 0


class OnlineOrderLine(models.Model):
    order = models.ForeignKey(OnlineOrder, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["order", "product"], name="one_online_line_per_product")]


class OnlineOrderItem(models.Model):
    """Batch reserved for a line (FEFO), taken from stock at checkout."""

    line = models.ForeignKey(OnlineOrderLine, on_delete=models.CASCADE, related_name="items")
    batch = models.ForeignKey(Batch, on_delete=models.PROTECT)
    quantity = models.PositiveIntegerField()
    returned_quantity = models.PositiveIntegerField(default=0)


class Payment(models.Model):
    order = models.ForeignKey(OnlineOrder, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField(max_length=6, choices=PayMethod.choices)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=PayStatus.choices, default=PayStatus.UNPAID)
    gateway_ref = models.CharField(max_length=120, blank=True, db_index=True, help_text="Gateway transaction / session id")
    tran_id = models.CharField(max_length=60, unique=True, help_text="Our reference sent to the gateway")
    raw = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
