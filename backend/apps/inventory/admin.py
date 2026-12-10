from django.contrib import admin

from .models import Batch, GoodsReceipt, GoodsReceiptLine, Stock, StockLedger


@admin.register(Batch)
class BatchAdmin(admin.ModelAdmin):
    list_display = ("product", "batch_no", "expiry_date", "cost_price", "mrp")
    search_fields = ("batch_no", "product__name")
    list_filter = ("expiry_date",)
    autocomplete_fields = ("product",)


@admin.register(Stock)
class StockAdmin(admin.ModelAdmin):
    """Read-only: stock must change through the app so the ledger stays correct."""

    list_display = ("branch", "batch", "quantity", "updated_at")
    list_filter = ("branch",)
    search_fields = ("batch__product__name", "batch__batch_no")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StockLedger)
class StockLedgerAdmin(StockAdmin):
    list_display = ("created_at", "branch", "product", "batch", "change", "balance_after", "reason", "ref_id", "user")
    list_filter = ("branch", "reason")
    search_fields = ("product__name", "ref_id")


class GoodsReceiptLineInline(admin.TabularInline):
    model = GoodsReceiptLine
    extra = 0
    can_delete = False
    readonly_fields = ("batch", "quantity", "cost_price")


@admin.register(GoodsReceipt)
class GoodsReceiptAdmin(admin.ModelAdmin):
    list_display = ("code", "branch", "supplier_name", "supplier_invoice_no", "received_by", "created_at")
    inlines = [GoodsReceiptLineInline]
    readonly_fields = ("code", "branch", "received_by")

    def has_add_permission(self, request):
        return False  # receive stock from the app so batches and the ledger are created
