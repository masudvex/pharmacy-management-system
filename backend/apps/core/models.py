from django.conf import settings
from django.core.cache import cache
from django.db import models

# Business settings the owner can change without a developer.
# Values here are only defaults; a row in the Setting table overrides them.
DEFAULT_SETTINGS = {
    "customer_return_days": 3,
    "customer_return_deduction_pct": 10,
    "vendor_return_days": 15,
    "vendor_return_deduction_pct": 0,
    "no_return_if_expiring_within_days": 30,
    "expiry_alert_days": [90, 60, 30],
    "unpaid_order_minutes": 30,
    "delivery_fee": 60,
    "free_delivery_above": 1000,
    # Maximum POS discount (%) a role may give without approval.
    "max_discount_pct": {
        "CASHIER": 5,
        "BRANCH_MANAGER": 15,
        "MANAGER_HO": 25,
        "OWNER": 100,
    },
}

CACHE_KEY = "setting:{}"


class Setting(models.Model):
    key = models.CharField(max_length=100, unique=True)
    value = models.JSONField()
    description = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.key

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        cache.delete(CACHE_KEY.format(self.key))

    @classmethod
    def get(cls, key, default=None):
        cached = cache.get(CACHE_KEY.format(key))
        if cached is not None:
            return cached
        row = cls.objects.filter(key=key).first()
        if row is not None:
            value = row.value
        else:
            value = DEFAULT_SETTINGS.get(key, default)
        cache.set(CACHE_KEY.format(key), value, 600)
        return value


class Counter(models.Model):
    """Gap-free running numbers for invoices, transfers, receipts."""

    key = models.CharField(max_length=60, unique=True)
    value = models.PositiveIntegerField(default=0)

    @classmethod
    def next_code(cls, prefix):
        """Returns codes like INV-DHN-20261209-0007. Must be called inside a transaction."""
        from django.db import transaction
        from django.utils import timezone

        day = timezone.localdate().strftime("%Y%m%d")
        key = f"{prefix}-{day}"
        with transaction.atomic():
            row, _ = cls.objects.select_for_update().get_or_create(key=key)
            row.value += 1
            row.save(update_fields=["value"])
        return f"{key}-{row.value:04d}"


class AuditLog(models.Model):
    """Who did what, when. Written for price changes, adjustments, discounts, approvals."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL
    )
    action = models.CharField(max_length=100)
    object_type = models.CharField(max_length=100, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    data = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.user} {self.action}"

    @classmethod
    def log(cls, user, action, obj=None, **data):
        return cls.objects.create(
            user=user if (user and user.is_authenticated) else None,
            action=action,
            object_type=obj.__class__.__name__ if obj is not None else "",
            object_id=str(obj.pk) if obj is not None else "",
            data=data,
        )
