from django.contrib import admin

from .models import Sale, SaleLine


class SaleLineInline(admin.TabularInline):
    model = SaleLine
    extra = 0
    can_delete = False
    readonly_fields = ("product", "batch", "quantity", "unit_price", "unit_cost", "line_total", "returned_quantity")


@admin.register(Sale)
class SaleAdmin(admin.ModelAdmin):
    list_display = ("invoice_no", "branch", "cashier", "total", "payment_method", "status", "created_at")
    list_filter = ("branch", "payment_method", "status")
    search_fields = ("invoice_no", "customer_phone")
    date_hierarchy = "created_at"
    inlines = [SaleLineInline]
    readonly_fields = [f.name for f in Sale._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
