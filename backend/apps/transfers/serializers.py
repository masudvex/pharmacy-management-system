from rest_framework import serializers

from apps.accounts.models import Branch
from apps.catalog.models import Product

from .models import Transfer, TransferItem, TransferLine


class TransferItemSerializer(serializers.ModelSerializer):
    batch_no = serializers.CharField(source="batch.batch_no")
    expiry_date = serializers.DateField(source="batch.expiry_date")

    class Meta:
        model = TransferItem
        fields = ["id", "batch", "batch_no", "expiry_date", "qty_sent", "qty_received", "receive_note"]


class TransferLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    items = TransferItemSerializer(many=True, read_only=True)

    class Meta:
        model = TransferLine
        fields = ["id", "product", "product_name", "qty_requested", "qty_approved", "items"]


class TransferSerializer(serializers.ModelSerializer):
    lines = TransferLineSerializer(many=True, read_only=True)
    from_branch_code = serializers.CharField(source="from_branch.code")
    to_branch_code = serializers.CharField(source="to_branch.code")
    status_label = serializers.CharField(source="get_status_display")
    requested_by_name = serializers.CharField(source="requested_by.__str__")

    class Meta:
        model = Transfer
        fields = [
            "id", "code", "status", "status_label", "from_branch", "from_branch_code", "to_branch",
            "to_branch_code", "note", "requested_by_name", "created_at", "approved_at", "dispatched_at",
            "received_at", "has_discrepancy", "lines",
        ]


class RequestLineIn(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1)


class RequestIn(serializers.Serializer):
    to_branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.filter(is_active=True), required=False)
    from_branch = serializers.PrimaryKeyRelatedField(queryset=Branch.objects.filter(is_active=True), required=False)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)
    lines = RequestLineIn(many=True)


class ApproveIn(serializers.Serializer):
    quantities = serializers.DictField(child=serializers.IntegerField(min_value=0), required=False,
                                       help_text="{line_id: approved quantity}")


class ReceiveItemIn(serializers.Serializer):
    quantity = serializers.IntegerField(min_value=0)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True)


class ReceiveIn(serializers.Serializer):
    items = serializers.DictField(child=ReceiveItemIn(), required=False,
                                  help_text="{item_id: {quantity, note}}")


class RejectIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)
