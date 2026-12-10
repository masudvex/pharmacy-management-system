from django.contrib.postgres.indexes import GinIndex
from django.db import models


class Category(models.Model):
    name = models.CharField(max_length=100)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")

    class Meta:
        verbose_name_plural = "categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Manufacturer(models.Model):
    name = models.CharField(max_length=150, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class DosageForm(models.TextChoices):
    TABLET = "TABLET", "Tablet"
    CAPSULE = "CAPSULE", "Capsule"
    SYRUP = "SYRUP", "Syrup"
    SUSPENSION = "SUSPENSION", "Suspension"
    INJECTION = "INJECTION", "Injection"
    CREAM = "CREAM", "Cream / Ointment"
    DROPS = "DROPS", "Drops"
    INHALER = "INHALER", "Inhaler"
    DEVICE = "DEVICE", "Device / Equipment"
    OTHER = "OTHER", "Other"


class Product(models.Model):
    sku = models.CharField(max_length=40, unique=True)
    barcode = models.CharField(max_length=64, unique=True, null=True, blank=True)
    name = models.CharField(max_length=200, help_text="Brand name, e.g. Napa Extra")
    generic_name = models.CharField(max_length=200, blank=True, help_text="e.g. Paracetamol + Caffeine")
    strength = models.CharField(max_length=60, blank=True, help_text="e.g. 500 mg")
    form = models.CharField(max_length=20, choices=DosageForm.choices, default=DosageForm.TABLET)
    pack_size = models.CharField(max_length=60, blank=True, help_text="e.g. 10 x 10 strip")
    unit = models.CharField(max_length=20, default="pcs", help_text="Selling unit: pcs, strip, bottle, box")
    category = models.ForeignKey(Category, null=True, blank=True, on_delete=models.SET_NULL)
    manufacturer = models.ForeignKey(Manufacturer, null=True, blank=True, on_delete=models.SET_NULL)
    mrp = models.DecimalField(max_digits=12, decimal_places=2, help_text="Default retail price per unit")
    is_rx = models.BooleanField("Prescription required", default=False)
    is_cold_chain = models.BooleanField(default=False)
    is_returnable = models.BooleanField(default=True)
    reorder_level = models.PositiveIntegerField(default=0, help_text="Alert when branch stock falls below")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        indexes = [
            # Fast "type a few letters" search; needs the pg_trgm extension
            # (created by docker/postgres/init.sql).
            GinIndex(fields=["name"], name="product_name_trgm", opclasses=["gin_trgm_ops"]),
            GinIndex(fields=["generic_name"], name="product_generic_trgm", opclasses=["gin_trgm_ops"]),
        ]

    def save(self, *args, **kwargs):
        # Cold-chain items are never returnable.
        if self.is_cold_chain:
            self.is_returnable = False
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} {self.strength}".strip()
