from django.contrib import admin

from .models import GroupPrice, LedgerEntry, Vendor, VendorGroup, VendorOrder


@admin.register(VendorGroup)
class VendorGroupAdmin(admin.ModelAdmin):
    list_display = ("name", "discount_pct", "return_deduction_pct")


@admin.register(GroupPrice)
class GroupPriceAdmin(admin.ModelAdmin):
    list_display = ("group", "product", "price")
    autocomplete_fields = ("product",)


@admin.register(Vendor)
class VendorAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "group", "credit_limit", "payment_terms_days", "is_active")
    list_filter = ("group", "is_active")
    search_fields = ("code", "name", "phone")


@admin.register(VendorOrder)
class VendorOrderAdmin(admin.ModelAdmin):
    list_display = ("code", "vendor", "status", "total", "created_at")
    list_filter = ("status",)
    readonly_fields = [f.name for f in VendorOrder._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(LedgerEntry)
class LedgerAdmin(admin.ModelAdmin):
    list_display = ("created_at", "vendor", "entry_type", "amount", "balance_after", "ref")
    list_filter = ("entry_type",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
