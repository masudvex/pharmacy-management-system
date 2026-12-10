import json

from rest_framework import serializers

from apps.accounts.models import User
from apps.catalog.models import Product

from .models import Customer, OnlineOrder, OnlineOrderItem, OnlineOrderLine, PayMethod


class RegisterIn(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    phone = serializers.RegexField(r"^01\d{9}$", error_messages={"invalid": "Enter an 11-digit mobile number like 01712345678."})
    password = serializers.CharField(min_length=8, write_only=True)
    address = serializers.CharField(required=False, allow_blank=True, default="")

    def validate_phone(self, v):
        if User.objects.filter(username=v).exists():
            raise serializers.ValidationError("This number is already registered. Please log in.")
        return v


class CustomerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Customer
        fields = ["id", "name", "phone", "address", "wallet_balance"]


class ShopProductSerializer(serializers.ModelSerializer):
    in_stock = serializers.IntegerField(read_only=True)  # capped, so we never reveal exact warehouse stock
    manufacturer_name = serializers.CharField(source="manufacturer.name", default="", read_only=True)

    class Meta:
        model = Product
        fields = ["id", "name", "generic_name", "strength", "form", "pack_size", "manufacturer_name", "mrp", "is_rx", "in_stock"]


class ItemSerializer(serializers.ModelSerializer):
    batch_no = serializers.CharField(source="batch.batch_no")
    expiry_date = serializers.DateField(source="batch.expiry_date")

    class Meta:
        model = OnlineOrderItem
        fields = ["id", "batch_no", "expiry_date", "quantity", "returned_quantity"]


class LineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    is_returnable = serializers.BooleanField(source="product.is_returnable")
    items = ItemSerializer(many=True, read_only=True)

    class Meta:
        model = OnlineOrderLine
        fields = ["id", "product", "product_name", "is_returnable", "quantity", "unit_price", "items"]


class OrderSerializer(serializers.ModelSerializer):
    lines = LineSerializer(many=True, read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    payment_method_label = serializers.CharField(source="get_payment_method_display", read_only=True)
    customer_name = serializers.CharField(source="customer.name", read_only=True)
    rider_name = serializers.CharField(source="rider.__str__", default=None, read_only=True)
    amount_due_on_delivery = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    has_prescription = serializers.SerializerMethodField()

    class Meta:
        model = OnlineOrder
        fields = ["id", "code", "status", "status_label", "customer_name", "ship_name", "ship_phone", "ship_address",
                  "note", "subtotal", "delivery_fee", "wallet_used", "total", "amount_due_on_delivery",
                  "payment_method", "payment_method_label", "payment_status", "rx_status", "rx_note", "has_prescription",
                  "rider", "rider_name", "created_at", "delivered_at", "cancel_reason", "lines"]

    def get_has_prescription(self, o):
        return bool(o.prescription)


class CartLineIn(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1, max_value=500)


class CheckoutIn(serializers.Serializer):
    """multipart form: `lines` is a JSON text, `prescription` an optional image / PDF."""

    lines = serializers.CharField()
    ship_name = serializers.CharField(max_length=120)
    ship_phone = serializers.RegexField(r"^01\d{9}$")
    ship_address = serializers.CharField(max_length=500)
    payment_method = serializers.ChoiceField(choices=PayMethod.choices)
    use_wallet = serializers.BooleanField(default=False)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    prescription = serializers.FileField(required=False, allow_null=True)

    def validate_lines(self, raw):
        try:
            data = json.loads(raw)
        except ValueError:
            raise serializers.ValidationError("Cart is not valid.")
        s = CartLineIn(data=data, many=True)
        s.is_valid(raise_exception=True)
        return s.validated_data

    def validate_prescription(self, f):
        if f and f.size > 8 * 1024 * 1024:
            raise serializers.ValidationError("File is too big (limit 8 MB).")
        if f and f.content_type not in ("image/jpeg", "image/png", "image/webp", "application/pdf"):
            raise serializers.ValidationError("Upload a JPG, PNG or PDF.")
        return f


class ReturnLineIn(serializers.Serializer):
    item = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class ReturnIn(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
    lines = ReturnLineIn(many=True)
