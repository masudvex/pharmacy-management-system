from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import Branch, User


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_main", "is_active", "phone")
    list_filter = ("is_main", "is_active")
    search_fields = ("name", "code")


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "get_full_name", "role", "branch", "is_active")
    list_filter = ("role", "branch", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (("Pharmacy", {"fields": ("role", "branch", "phone")}),)
    add_fieldsets = BaseUserAdmin.add_fieldsets + (("Pharmacy", {"fields": ("role", "branch", "phone")}),)
