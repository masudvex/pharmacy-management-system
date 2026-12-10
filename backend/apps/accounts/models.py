from django.contrib.auth.models import AbstractUser
from django.db import models


class Branch(models.Model):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=10, unique=True, help_text="Short code used on invoices, e.g. MAIN, DHN")
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    is_main = models.BooleanField(default=False, help_text="Main branch / central warehouse")
    is_active = models.BooleanField(default=True)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    class Meta:
        ordering = ["-is_main", "name"]
        verbose_name_plural = "branches"
        constraints = [
            models.UniqueConstraint(
                fields=["is_main"], condition=models.Q(is_main=True), name="only_one_main_branch"
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.code})"

    @classmethod
    def main(cls):
        return cls.objects.get(is_main=True)


class Role(models.TextChoices):
    OWNER = "OWNER", "Owner"
    MANAGER_HO = "MANAGER_HO", "Head-office manager"
    WAREHOUSE = "WAREHOUSE", "Warehouse staff"
    BRANCH_MANAGER = "BRANCH_MANAGER", "Branch manager"
    CASHIER = "CASHIER", "Cashier / Pharmacist"
    ACCOUNTANT = "ACCOUNTANT", "Accountant"
    VENDOR = "VENDOR", "Vendor (wholesale buyer)"
    CUSTOMER = "CUSTOMER", "Online customer"
    RIDER = "RIDER", "Delivery rider"


HEAD_OFFICE_ROLES = {Role.OWNER, Role.MANAGER_HO, Role.WAREHOUSE, Role.ACCOUNTANT}


class User(AbstractUser):
    role = models.CharField(max_length=20, choices=Role.choices, default=Role.CASHIER)
    branch = models.ForeignKey(
        Branch, null=True, blank=True, on_delete=models.PROTECT, related_name="staff"
    )
    phone = models.CharField(max_length=20, blank=True)

    @property
    def is_head_office(self):
        return self.is_superuser or self.role in HEAD_OFFICE_ROLES

    def __str__(self):
        return self.get_full_name() or self.username
