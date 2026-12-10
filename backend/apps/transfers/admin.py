from django.contrib import admin

from .models import Transfer, TransferLine


class TransferLineInline(admin.TabularInline):
    model = TransferLine
    extra = 0
    can_delete = False
    readonly_fields = ("product", "qty_requested", "qty_approved")


@admin.register(Transfer)
class TransferAdmin(admin.ModelAdmin):
    list_display = ("code", "from_branch", "to_branch", "status", "has_discrepancy", "created_at")
    list_filter = ("status", "has_discrepancy", "to_branch")
    search_fields = ("code",)
    inlines = [TransferLineInline]
    readonly_fields = [f.name for f in Transfer._meta.fields]

    def has_add_permission(self, request):
        return False
