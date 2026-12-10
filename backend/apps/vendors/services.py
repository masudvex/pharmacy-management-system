from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.accounts.models import Branch
from apps.core.exceptions import BusinessError
from apps.core.models import AuditLog, Counter
from apps.core.realtime import HEADOFFICE, publish, vendor_group
from apps.inventory import services as inv
from apps.inventory.models import Reason
from apps.sales.services import money

from .models import (EntryType, GroupPrice, LedgerEntry, OrderStatus as S, Vendor, VendorOrder,
                     VendorOrderItem, VendorOrderLine)


def wholesale_price(vendor, product):
    fixed = GroupPrice.objects.filter(group_id=vendor.group_id, product=product).values_list("price", flat=True).first()
    if fixed is not None:
        return money(fixed)
    return money(product.mrp * (Decimal(100) - vendor.group.discount_pct) / Decimal(100))


def balance(vendor_id):
    return LedgerEntry.objects.filter(vendor_id=vendor_id).aggregate(b=Sum("amount"))["b"] or Decimal(0)


@transaction.atomic
def post_entry(vendor_id, entry_type, amount, user=None, ref="", note="", due_date=None):
    """Add a ledger row. Locks the vendor row so balances stay in order."""
    Vendor.objects.select_for_update().get(pk=vendor_id)
    new_balance = balance(vendor_id) + amount
    return LedgerEntry.objects.create(
        vendor_id=vendor_id, entry_type=entry_type, amount=amount, balance_after=new_balance,
        ref=ref, note=note, user=user, due_date=due_date,
    )


def _event(order, action):
    publish([HEADOFFICE, vendor_group(order.vendor_id)], "vendor_order.updated",
            {"id": order.id, "code": order.code, "status": order.status, "action": action,
             "vendor_id": order.vendor_id, "vendor_name": order.vendor.name})


def _lock(order_id):
    return VendorOrder.objects.select_for_update().select_related("vendor", "vendor__group").get(pk=order_id)


def _require(order, *statuses):
    if order.status not in statuses:
        raise BusinessError(f"Order {order.code} is {order.get_status_display().lower()}; this step is not allowed now.",
                            code="bad_status")


@transaction.atomic
def place_order(vendor, lines, user, note=""):
    """lines: [{product, quantity}]. Flags the order if it would exceed the credit limit."""
    if not vendor.is_active:
        raise BusinessError("This vendor account is inactive.")
    if not lines:
        raise BusinessError("Add at least one product.")
    estimate, seen = Decimal(0), set()
    order = VendorOrder.objects.create(code=Counter.next_code("VO"), vendor=vendor, placed_by=user, note=note)
    for line in lines:
        p = line["product"]
        if p.id in seen:
            raise BusinessError(f"{p} is listed twice.")
        seen.add(p.id)
        price = wholesale_price(vendor, p)
        VendorOrderLine.objects.create(order=order, product=p, unit_price=price, qty_requested=line["quantity"])
        estimate += price * line["quantity"]
    order.over_credit_limit = balance(vendor.id) + estimate > vendor.credit_limit
    order.save(update_fields=["over_credit_limit"])
    _event(order, "placed")
    return order


@transaction.atomic
def confirm(order_id, user, approved=None):
    """Head office confirms (and may reduce quantities). Over-limit orders need an explicit override."""
    o = _lock(order_id)
    _require(o, S.PLACED)
    approved = approved or {}
    any_left, estimate = False, Decimal(0)
    for line in o.lines.all():
        q = approved.get(line.id, line.qty_requested)
        line.qty_approved = q
        line.save(update_fields=["qty_approved"])
        any_left = any_left or q > 0
        estimate += line.unit_price * q
    if not any_left:
        raise BusinessError("Nothing approved. Use reject instead.")
    over = balance(o.vendor_id) + estimate > o.vendor.credit_limit
    if over:
        AuditLog.log(user, "vendor_order.credit_override", o, estimate=str(estimate), limit=str(o.vendor.credit_limit))
    o.status, o.confirmed_by, o.confirmed_at, o.over_credit_limit = S.CONFIRMED, user, timezone.now(), over
    o.save(update_fields=["status", "confirmed_by", "confirmed_at", "over_credit_limit"])
    _event(o, "confirmed")
    return o


@transaction.atomic
def reject(order_id, user, reason=""):
    o = _lock(order_id)
    _require(o, S.PLACED, S.CONFIRMED)
    o.status = S.REJECTED
    o.note = (o.note + f" | Rejected: {reason}").strip(" |")[:255]
    o.save(update_fields=["status", "note"])
    AuditLog.log(user, "vendor_order.reject", o, reason=reason)
    _event(o, "rejected")
    return o


@transaction.atomic
def cancel(order_id, user):
    o = _lock(order_id)
    _require(o, S.PLACED, S.CONFIRMED)
    o.status = S.CANCELLED
    o.save(update_fields=["status"])
    _event(o, "cancelled")
    return o


@transaction.atomic
def dispatch(order_id, user):
    """Pack from the main branch (earliest expiry first) and post the invoice to the vendor's account."""
    o = _lock(order_id)
    _require(o, S.CONFIRMED)
    main = Branch.main()
    total = Decimal(0)
    for line in o.lines.select_related("product"):
        if not line.qty_approved:
            continue
        for alloc in inv.allocate_fefo(main.id, line.product, line.qty_approved):
            inv.remove_from_stock_row(alloc.stock, alloc.quantity, Reason.VENDOR_SALE, user, "VendorOrder", o.code)
            VendorOrderItem.objects.create(line=line, batch=alloc.stock.batch, quantity=alloc.quantity)
        total += money(line.unit_price * line.qty_approved)
    o.total, o.status, o.dispatched_by, o.dispatched_at = total, S.DISPATCHED, user, timezone.now()
    o.save(update_fields=["total", "status", "dispatched_by", "dispatched_at"])
    post_entry(o.vendor_id, EntryType.INVOICE, total, user, ref=o.code,
               due_date=timezone.localdate() + timedelta(days=o.vendor.payment_terms_days))
    _event(o, "dispatched")
    return o


@transaction.atomic
def mark_delivered(order_id, user):
    o = _lock(order_id)
    _require(o, S.DISPATCHED)
    o.status, o.delivered_at = S.DELIVERED, timezone.now()
    o.save(update_fields=["status", "delivered_at"])
    _event(o, "delivered")
    return o


@transaction.atomic
def record_payment(vendor, amount, user, method="CASH", ref="", note=""):
    amount = money(amount)
    if amount <= 0:
        raise BusinessError("Payment must be more than zero.")
    entry = post_entry(vendor.id, EntryType.PAYMENT, -amount, user, ref=ref, note=f"{method} {note}".strip())
    publish([HEADOFFICE, vendor_group(vendor.id)], "vendor.payment",
            {"vendor_id": vendor.id, "amount": amount, "balance": entry.balance_after})
    return entry


def ageing(vendor):
    """Split what the vendor owes into buckets by invoice age (payments clear the oldest invoices first)."""
    owed = balance(vendor.id)
    buckets = {"current": Decimal(0), "d1_30": Decimal(0), "d31_60": Decimal(0), "d60_plus": Decimal(0)}
    if owed <= 0:
        return buckets
    today = timezone.localdate()
    remaining = owed
    invoices = vendor.ledger.filter(amount__gt=0).order_by("-created_at", "-id")  # newest first
    for e in invoices:
        part = min(remaining, e.amount)
        if part <= 0:
            break
        late = (today - (e.due_date or e.created_at.date())).days
        key = "current" if late <= 0 else "d1_30" if late <= 30 else "d31_60" if late <= 60 else "d60_plus"
        buckets[key] += part
        remaining -= part
    return buckets
