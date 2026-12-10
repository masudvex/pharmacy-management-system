from django.contrib import admin

from .models import Customer, OnlineOrder, Payment


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "wallet_balance", "created_at")
    search_fields = ("name", "phone")


@admin.register(OnlineOrder)
class OnlineOrderAdmin(admin.ModelAdmin):
    list_display = ("code", "customer", "status", "payment_method", "payment_status", "total", "created_at")
    list_filter = ("status", "payment_method", "payment_status", "rx_status")
    search_fields = ("code", "ship_phone")
    readonly_fields = [f.name for f in OnlineOrder._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("tran_id", "order", "method", "amount", "status", "paid_at")
    list_filter = ("method", "status")
    readonly_fields = [f.name for f in Payment._meta.fields]

    def has_add_permission(self, request):
        return False
