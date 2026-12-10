from rest_framework import serializers

from apps.accounts.models import Role, User
from apps.catalog.models import Product

from . import services
from .models import GroupPrice, LedgerEntry, Vendor, VendorGroup, VendorOrder, VendorOrderItem, VendorOrderLine


class VendorGroupSerializer(serializers.ModelSerializer):
    class Meta:
        model = VendorGroup
        fields = ["id", "name", "discount_pct", "return_deduction_pct"]


class GroupPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = GroupPrice
        fields = ["id", "group", "product", "price"]


class VendorSerializer(serializers.ModelSerializer):
    group_name = serializers.CharField(source="group.name", read_only=True)
    balance = serializers.SerializerMethodField()
    username = serializers.CharField(source="user.username", read_only=True, default=None)
    # Write-only: create or reset the vendor's portal login.
    login_username = serializers.CharField(write_only=True, required=False, allow_blank=True)
    login_password = serializers.CharField(write_only=True, required=False, allow_blank=True, min_length=8)

    class Meta:
        model = Vendor
        fields = ["id", "code", "name", "owner_name", "phone", "address", "group", "group_name", "credit_limit",
                  "payment_terms_days", "is_active", "balance", "username", "login_username", "login_password"]

    def get_balance(self, obj):
        # Annotated by the view for lists; fall back to a query for single objects.
        value = getattr(obj, "balance_annot", None)
        return value if value is not None else services.balance(obj.id)

    def _apply_login(self, vendor, validated):
        username = validated.pop("login_username", "")
        password = validated.pop("login_password", "")
        if not username:
            return
        user = vendor.user or User(role=Role.VENDOR)
        user.username, user.role, user.first_name, user.branch = username, Role.VENDOR, vendor.name[:150], None
        if password:
            user.set_password(password)
        elif not user.pk:
            raise serializers.ValidationError({"login_password": "Set a password (8+ characters) for the new login."})
        user.save()
        vendor.user = user
        vendor.save(update_fields=["user"])

    def create(self, validated_data):
        login = {k: validated_data.pop(k, "") for k in ("login_username", "login_password")}
        vendor = super().create(validated_data)
        self._apply_login(vendor, login)
        return vendor

    def update(self, instance, validated_data):
        login = {k: validated_data.pop(k, "") for k in ("login_username", "login_password")}
        vendor = super().update(instance, validated_data)
        self._apply_login(vendor, login)
        return vendor


class LedgerSerializer(serializers.ModelSerializer):
    entry_label = serializers.CharField(source="get_entry_type_display", read_only=True)

    class Meta:
        model = LedgerEntry
        fields = ["id", "created_at", "entry_type", "entry_label", "amount", "balance_after", "due_date", "ref", "note"]


class ItemSerializer(serializers.ModelSerializer):
    batch_no = serializers.CharField(source="batch.batch_no")
    expiry_date = serializers.DateField(source="batch.expiry_date")

    class Meta:
        model = VendorOrderItem
        fields = ["id", "batch_no", "expiry_date", "quantity"]


class LineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.__str__")
    items = ItemSerializer(many=True, read_only=True)

    class Meta:
        model = VendorOrderLine
        fields = ["id", "product", "product_name", "unit_price", "qty_requested", "qty_approved", "items"]


class OrderSerializer(serializers.ModelSerializer):
    lines = LineSerializer(many=True, read_only=True)
    vendor_name = serializers.CharField(source="vendor.name", read_only=True)
    vendor_code = serializers.CharField(source="vendor.code", read_only=True)
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    estimate = serializers.SerializerMethodField()

    class Meta:
        model = VendorOrder
        fields = ["id", "code", "vendor", "vendor_name", "vendor_code", "status", "status_label", "note",
                  "over_credit_limit", "total", "estimate", "created_at", "confirmed_at", "dispatched_at",
                  "delivered_at", "lines"]

    def get_estimate(self, obj):
        return sum((l.unit_price * (l.qty_approved if l.qty_approved is not None else l.qty_requested))
                   for l in obj.lines.all())


class OrderLineIn(serializers.Serializer):
    product = serializers.PrimaryKeyRelatedField(queryset=Product.objects.filter(is_active=True))
    quantity = serializers.IntegerField(min_value=1)


class OrderIn(serializers.Serializer):
    vendor = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.filter(is_active=True), required=False)
    note = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")
    lines = OrderLineIn(many=True)


class ConfirmIn(serializers.Serializer):
    quantities = serializers.DictField(child=serializers.IntegerField(min_value=0), required=False)


class RejectIn(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PaymentIn(serializers.Serializer):
    vendor = serializers.PrimaryKeyRelatedField(queryset=Vendor.objects.all())
    amount = serializers.DecimalField(max_digits=12, decimal_places=2, min_value=0.01)
    method = serializers.ChoiceField(choices=["CASH", "BANK", "BKASH", "NAGAD", "CHEQUE"], default="CASH")
    ref = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
