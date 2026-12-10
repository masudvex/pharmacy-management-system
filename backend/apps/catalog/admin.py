from django.contrib import admin

from .models import Category, Manufacturer, Product


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "strength", "generic_name", "form", "mrp", "is_rx", "is_cold_chain", "is_active")
    list_filter = ("form", "is_rx", "is_cold_chain", "is_returnable", "is_active", "category")
    search_fields = ("name", "generic_name", "sku", "barcode")
    autocomplete_fields = ("manufacturer", "category")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    search_fields = ("name",)


@admin.register(Manufacturer)
class ManufacturerAdmin(admin.ModelAdmin):
    search_fields = ("name",)
