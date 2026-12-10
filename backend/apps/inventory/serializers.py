from rest_framework import serializers

from apps.accounts.models import Branch
from apps.catalog.models import Product

from .models import Batch, GoodsReceipt, GoodsReceiptLine, Reason, Stock, StockLedger


class BatchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Batch
        fields = ["id", "product", "batch_no", "expiry_date", "cost_price", "mrp"]


class StockRowSerializer(serializers.ModelSerializer):
    """One batch at one branch."""

    product_id = serializers.IntegerField(source="batch.product_id")
    product_name = serializers.CharField(source="batch.product.__str__")
    batch_no = serializers.CharField(source="batch.batch_no")
    expiry_date = serializers.DateField(source="batch.expiry_date")
    mrp = serializers.DecimalField(source="batch.mrp", max_digits=12, decimal_places=2)
    branch_code = serializers.CharField(source="branch.code")

    class Meta:
        model = Stock
        fields = ["id", "branch", "branch_code", "product_id", "product_name", "batch", "batch_no",
                  "expiry_date", "mrp", "quantity"]


class StockSummarySerializer(serializers.Serializer):
    """Per-product total at a branch."""

    product_id = serializers.IntegerField(source="id")
    sku = serializers.CharField()
    name = serializers.CharField()
    strength = serializers.CharField()
    generic_name = serializers.CharField()
    mrp = serializers.DecimalField(max_digits=12, decimal_places=2)
    reorder_level = serializers.IntegerField()
    quantity = serializers.IntegerField()
    nearest_expiry = serializers.DateField(allow_null=True)
    is_low = serializers.SerializerMethodField()

    def get_is_low(self, obj):
        return obj.quantity <= obj.reorder_level


class ReceiptLineInSerializer(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    batch_no = serializers.CharField(max_length=60)
    expiry_date = serializers.DateField()
    cost_price = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0)
    mrp = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0, required=False)
    quantity = serializers.IntegerField(min_value=1)


class ReceiptInSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.filter(is_active=True), required=False)
    supplier_name = serializers.CharField(max_length=150)
    supplier_invoice_no = serializers.CharField(max_length=60, required=False, allow_blank=True)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)
    lines = ReceiptLineInSerializer(many=True)


class ReceiptLineSerializer(serializers.ModelSerializer):
    batch = BatchSerializer()
    product_name = serializers.CharField(source="batch.product.__str__")

    class Meta:
        model = GoodsReceiptLine
        fields = ["id", "product_name", "batch", "quantity", "cost_price"]


class ReceiptSerializer(serializers.ModelSerializer):
    lines = ReceiptLineSerializer(many=True, read_only=True)
    branch_code = serializers.CharField(source="branch.code")
    received_by_name = serializers.CharField(source="received_by.__str__")

    class Meta:
        model = GoodsReceipt
        fields = ["id", "code", "branch", "branch_code", "supplier_name", "supplier_invoice_no", "note",
                  "received_by_name", "created_at", "lines"]


ADJUSTMENT_REASONS = [Reason.ADJUST_PLUS, Reason.ADJUST_MINUS, Reason.DAMAGED, Reason.EXPIRED]


class AdjustmentInSerializer(serializers.Serializer):
    branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.all(), required=False)
    batch = serializers.PrimaryKeyRelatedField(queryset=Batch.objects.select_related("product"))
    change = serializers.IntegerField(help_text="Positive adds stock, negative removes it")
    reason = serializers.ChoiceField(choices=[(r.value, r.label) for r in ADJUSTMENT_REASONS])
    note = serializers.CharField(max_length=255)

    def validate(self, data):
        if data["change"] == 0:
            raise serializers.ValidationError("Change cannot be zero.")
        if data["change"] > 0 and data["reason"] != Reason.ADJUST_PLUS:
            raise serializers.ValidationError("Only 'Adjustment (+)' can add stock.")
        if data["change"] < 0 and data["reason"] == Reason.ADJUST_PLUS:
            raise serializers.ValidationError("Use a removing reason for negative changes.")
        return data


class LedgerSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    batch_no = serializers.CharField(source="batch.batch_no")
    branch_code = serializers.CharField(source="branch.code")
    reason_label = serializers.CharField(source="get_reason_display")
    user_name = serializers.CharField(source="user.__str__", default="")

    class Meta:
        model = StockLedger
        fields = ["id", "created_at", "branch_code", "product_name", "batch_no", "change", "balance_after",
                  "reason", "reason_label", "ref_type", "ref_id", "note", "user_name"]
