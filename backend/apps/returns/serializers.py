from rest_framework import serializers

from .models import Condition, Refund, ReturnLine, ReturnRequest


class ReturnLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    batch_no = serializers.CharField(source="batch.batch_no")

    class Meta:
        model = ReturnLine
        fields = ["id", "product_name", "batch_no", "quantity", "unit_price", "condition"]


class ReturnSerializer(serializers.ModelSerializer):
    lines = ReturnLineSerializer(many=True, read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    source_label = serializers.CharField(source="get_source_display", read_only=True)
    ref = serializers.SerializerMethodField()
    who = serializers.SerializerMethodField()

    class Meta:
        model = ReturnRequest
        fields = ["id", "code", "source", "source_label", "ref", "who", "status", "status_label", "reason", "staff_note",
                  "window_ends_at", "deduction_pct", "gross_amount", "deduction_amount", "refund_amount",
                  "created_at", "completed_at", "lines"]

    def get_ref(self, r):
        o = r.online_order or r.sale or r.vendor_order
        return getattr(o, "code", None) or getattr(o, "invoice_no", "")

    def get_who(self, r):
        return r.customer.name if r.customer else r.vendor.name if r.vendor else (r.sale.customer_name if r.sale else "")


class RefundSerializer(serializers.ModelSerializer):
    method_label = serializers.CharField(source="get_method_display", read_only=True)
    return_code = serializers.CharField(source="return_request.code", default="", read_only=True)
    order_code = serializers.CharField(source="online_order.code", default="", read_only=True)

    class Meta:
        model = Refund
        fields = ["id", "return_code", "order_code", "amount", "method", "method_label", "done", "to_name", "to_phone",
                  "reference", "note", "created_at", "done_at"]


class StaffReturnIn(serializers.Serializer):
    source = serializers.ChoiceField(choices=["ONLINE", "COUNTER", "VENDOR"])
    ref = serializers.CharField(help_text="Order code or invoice number")
    reason = serializers.CharField(max_length=255)
    lines = serializers.ListField(child=serializers.DictField())


class CompleteIn(serializers.Serializer):
    conditions = serializers.DictField(child=serializers.ChoiceField(choices=Condition.values))
    to_wallet = serializers.BooleanField(default=False)
