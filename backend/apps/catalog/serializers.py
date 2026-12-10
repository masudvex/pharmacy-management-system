from rest_framework import serializers

from .models import Category, Manufacturer, Product


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ["id", "name", "parent"]


class ManufacturerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Manufacturer
        fields = ["id", "name"]


class ProductSerializer(serializers.ModelSerializer):
    manufacturer_name = serializers.CharField(source="manufacturer.name", read_only=True, default="")
    category_name = serializers.CharField(source="category.name", read_only=True, default="")
    form_label = serializers.CharField(source="get_form_display", read_only=True)
    # Filled in by the list view when ?branch= is given.
    stock = serializers.IntegerField(read_only=True, required=False)

    class Meta:
        model = Product
        fields = [
            "id", "sku", "barcode", "name", "generic_name", "strength", "form", "form_label",
            "pack_size", "unit", "category", "category_name", "manufacturer", "manufacturer_name",
            "mrp", "is_rx", "is_cold_chain", "is_returnable", "reorder_level", "is_active", "stock",
        ]
