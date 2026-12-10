from rest_framework import serializers

from apps.catalog.models import Product

from .models import PaymentMethod, Sale, SaleLine


class SaleLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    batch_no = serializers.CharField(source="batch.batch_no")
    expiry_date = serializers.DateField(source="batch.expiry_date")

    class Meta:
        model = SaleLine
        fields = ["id", "product", "product_name", "batch", "batch_no", "expiry_date", "quantity",
                  "unit_price", "line_total", "returned_quantity"]


class SaleSerializer(serializers.ModelSerializer):
    lines = SaleLineSerializer(many=True, read_only=True)
    branch_code = serializers.CharField(source="branch.code")
    branch_name = serializers.CharField(source="branch.name")
    cashier_name = serializers.CharField(source="cashier.__str__")
    payment_method_label = serializers.CharField(source="get_payment_method_display")

    class Meta:
        model = Sale
        fields = [
            "id", "invoice_no", "branch", "branch_code", "branch_name", "cashier_name", "customer_name",
            "customer_phone", "subtotal", "discount_amount", "total", "paid_amount", "change_amount",
            "payment_method", "payment_method_label", "payment_ref", "status", "void_reason", "created_at", "lines", "is_offline", "offline_ref",
        ]


class CartItemIn(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1)
    rx_checked = serializers.BooleanField(default=False)


class SaleIn(serializers.Serializer):
    items = CartItemIn(many=True)
    discount_amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, default=0)
    payment_method = serializers.ChoiceField(choices=PaymentMethod.choices, default=PaymentMethod.CASH)
    paid_amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    payment_ref = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    client_uuid = serializers.UUIDField(required=False)
    sold_at = serializers.DateTimeField(required=False)
    offline_ref = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")

    def validate_sold_at(self, value):
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        if value > now + timedelta(minutes=10):
            raise serializers.ValidationError("The sale time is in the future. Check the till's clock.")
        if value < now - timedelta(days=7):
            raise serializers.ValidationError("This sale is older than 7 days. Ask head office to enter it.")
        return value
    customer_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    customer_phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")


class VoidIn(serializers.Serializer):
    reason = serializers.CharField(max_length=255)
