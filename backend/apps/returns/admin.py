from django.contrib import admin

from .models import Refund, ReturnRequest


@admin.register(ReturnRequest)
class ReturnAdmin(admin.ModelAdmin):
    list_display = ("code", "source", "status", "refund_amount", "created_at")
    list_filter = ("source", "status")
    readonly_fields = [f.name for f in ReturnRequest._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(Refund)
class RefundAdmin(admin.ModelAdmin):
    list_display = ("created_at", "method", "amount", "to_name", "done")
    list_filter = ("method", "done")
