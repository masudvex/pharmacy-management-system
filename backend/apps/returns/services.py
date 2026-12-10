"""Return policy (all numbers come from Settings, so the owner can change them):

  Customer (online or counter): within customer_return_days (3) of delivery / purchase,
      customer_return_deduction_pct (10%) is kept. Delivery fee is never refunded.
  Vendor: within vendor_return_days (15) of delivery; deduction from the vendor's price group
      (or vendor_return_deduction_pct when the group has none). Refund is a credit note on their account.
  Never returnable: products flagged not returnable (cold-chain), and batches expiring within
      no_return_if_expiring_within_days (30).
  Staff inspect the goods: only RESELLABLE ones go back to stock; NOT_ACCEPTED lines get no refund.
"""
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch
from apps.core.exceptions import BusinessError
from apps.core.models import AuditLog, Counter, Setting
from apps.core.realtime import HEADOFFICE, branch_group, customer_group, publish, vendor_group
from apps.inventory import services as inv
from apps.inventory.models import Reason
from apps.sales.services import money

from .models import Condition, Refund, RefundMethod, ReturnLine, ReturnRequest, ReturnStatus as S, Source


def policy(source, vendor=None):
    if source == Source.VENDOR:
        pct = vendor.group.return_deduction_pct or Decimal(str(Setting.get("vendor_return_deduction_pct", 0)))
        return int(Setting.get("vendor_return_days", 15)), Decimal(pct)
    return int(Setting.get("customer_return_days", 3)), Decimal(str(Setting.get("customer_return_deduction_pct", 10)))


def _event(rr, action):
    groups = [HEADOFFICE, branch_group(rr.branch_id)]
    if rr.customer_id:
        groups.append(customer_group(rr.customer_id))
    if rr.vendor_id:
        groups.append(vendor_group(rr.vendor_id))
    publish(groups, "return.updated", {"id": rr.id, "code": rr.code, "status": rr.status, "action": action})


def _check_item(product, batch, now):
    if not product.is_returnable:
        raise BusinessError(f"{product} cannot be returned (cold-chain or non-returnable item).", code="not_returnable")
    min_days = int(Setting.get("no_return_if_expiring_within_days", 30))
    if batch.expiry_date <= timezone.localdate() + timedelta(days=min_days):
        raise BusinessError(f"{product} expires within {min_days} days, so it cannot be returned.", code="near_expiry")


def _source_items(source, ref):
    """-> (items, base_time, branch, customer, vendor). Items expose .quantity, .returned_quantity, .batch, price."""
    if source == Source.ONLINE:
        if ref.status != "DELIVERED" or not ref.delivered_at:
            raise BusinessError("Only delivered orders can be returned.")
        items = [(i, i.line.product, i.line.unit_price) for l in ref.lines.all() for i in l.items.all()]
        return items, ref.delivered_at, Branch.main(), ref.customer, None
    if source == Source.COUNTER:
        if ref.status != "COMPLETED":
            raise BusinessError("This sale was voided.")
        items = [(l, l.product, l.unit_price) for l in ref.lines.all()]
        return items, ref.created_at, ref.branch, None, None
    if ref.status != "DELIVERED" and ref.status != "DISPATCHED":
        raise BusinessError("Only dispatched or delivered vendor orders can be returned.")
    items = [(i, i.line.product, i.line.unit_price) for l in ref.lines.all() for i in l.items.all()]
    return items, ref.delivered_at or ref.dispatched_at, Branch.main(), None, ref.vendor


@transaction.atomic
def create_return(source, ref, lines, user, reason):
    """lines: [{item: <id of order item / sale line>, quantity}]"""
    if not lines:
        raise BusinessError("Choose at least one item to return.")
    if not reason:
        raise BusinessError("Please give a reason.")
    items, base, branch, customer, vendor = _source_items(source, ref)
    by_id = {i.id: (i, p, price) for i, p, price in items}
    days, pct = policy(source, vendor)
    ends = base + timedelta(days=days)
    now = timezone.now()
    if now > ends:
        raise BusinessError(
            f"The return period of {days} days ended on {timezone.localtime(ends):%d %b %Y}.", code="window_closed")

    rr = ReturnRequest.objects.create(
        code=Counter.next_code("RET"), source=source, branch=branch, customer=customer, vendor=vendor,
        online_order=ref if source == Source.ONLINE else None, sale=ref if source == Source.COUNTER else None,
        vendor_order=ref if source == Source.VENDOR else None, reason=reason[:255], window_ends_at=ends,
        deduction_pct=pct, created_by=user)
    gross, seen = Decimal(0), set()
    for entry in lines:
        item_id, qty = entry["item"], entry["quantity"]
        if item_id in seen or item_id not in by_id:
            raise BusinessError("Invalid or repeated item in the return.")
        seen.add(item_id)
        item, product, price = by_id[item_id]
        _check_item(product, item.batch, now)
        if qty < 1 or qty > item.quantity - item.returned_quantity:
            raise BusinessError(f"{product}: only {item.quantity - item.returned_quantity} left that can be returned.")
        item.returned_quantity += qty
        item.save(update_fields=["returned_quantity"])
        kw = {"sale_line": item} if source == Source.COUNTER else {"online_item": item} if source == Source.ONLINE else {"vendor_item": item}
        ReturnLine.objects.create(request=rr, product=product, batch=item.batch, quantity=qty, unit_price=price, **kw)
        gross += price * qty
    _price_it(rr, gross)
    rr.save()
    _event(rr, "requested")
    return rr


def _price_it(rr, gross):
    rr.gross_amount = money(gross)
    rr.deduction_amount = money(gross * rr.deduction_pct / Decimal(100))
    rr.refund_amount = rr.gross_amount - rr.deduction_amount


def _source_item(line):
    return line.sale_line or line.online_item or line.vendor_item


def _release(rr, only=None):
    for line in rr.lines.all():
        if only is not None and line.id not in only:
            continue
        item = _source_item(line)
        item.returned_quantity -= line.quantity
        item.save(update_fields=["returned_quantity"])


def _lock(rid):
    return ReturnRequest.objects.select_for_update().get(pk=rid)


@transaction.atomic
def approve(rid, user, note=""):
    rr = _lock(rid)
    if rr.status != S.REQUESTED:
        raise BusinessError("This return was already handled.", code="bad_status")
    rr.status, rr.handled_by, rr.staff_note = S.APPROVED, user, note[:255]
    rr.save(update_fields=["status", "handled_by", "staff_note"])
    _event(rr, "approved")
    return rr


@transaction.atomic
def reject(rid, user, reason):
    rr = _lock(rid)
    if rr.status not in (S.REQUESTED, S.APPROVED):
        raise BusinessError("This return was already handled.", code="bad_status")
    _release(rr)
    rr.status, rr.handled_by, rr.staff_note = S.REJECTED, user, (reason or "")[:255]
    rr.save(update_fields=["status", "handled_by", "staff_note"])
    AuditLog.log(user, "return.reject", rr, reason=reason)
    _event(rr, "rejected")
    return rr


@transaction.atomic
def cancel_by_requester(rid, user):
    rr = _lock(rid)
    if rr.status != S.REQUESTED:
        raise BusinessError("This return can no longer be cancelled.", code="bad_status")
    _release(rr)
    rr.status = S.CANCELLED
    rr.save(update_fields=["status"])
    _event(rr, "cancelled")
    return rr


@transaction.atomic
def complete(rid, user, conditions, to_wallet=False):
    """Staff inspected the goods. conditions: {line_id: Condition}. Restocks good items and creates the refund."""
    rr = _lock(rid)
    if rr.status != S.APPROVED:
        raise BusinessError("Approve the return first.", code="bad_status")
    gross, rejected = Decimal(0), set()
    for line in rr.lines.select_related("batch", "product"):
        cond = conditions.get(line.id)
        if cond not in Condition.values:
            raise BusinessError(f"Set the condition of {line.product}.")
        line.condition = cond
        line.save(update_fields=["condition"])
        if cond == Condition.NOT_ACCEPTED:
            rejected.add(line.id)
            continue
        gross += line.unit_price * line.quantity
        if cond == Condition.RESELLABLE:
            inv.add_stock(rr.branch_id, line.batch, line.quantity, Reason.RETURN_IN, user, "Return", rr.code)
    _release(rr, only=rejected)
    _price_it(rr, gross)
    rr.status, rr.handled_by, rr.completed_at = S.COMPLETED, user, timezone.now()
    rr.save()
    if rr.refund_amount > 0:
        _pay_out(rr, user, to_wallet)
    AuditLog.log(user, "return.complete", rr, refund=str(rr.refund_amount))
    _event(rr, "completed")
    return rr


def _pay_out(rr, user, to_wallet):
    amount = rr.refund_amount
    now = timezone.now()
    if rr.source == Source.VENDOR:
        from apps.vendors.models import EntryType
        from apps.vendors.services import post_entry
        post_entry(rr.vendor_id, EntryType.CREDIT_NOTE, -amount, user, ref=rr.code, note="Return credit note")
        Refund.objects.create(return_request=rr, amount=amount, method=RefundMethod.CREDIT_NOTE, done=True,
                              done_at=now, done_by=user, to_name=rr.vendor.name)
        return
    if rr.source == Source.ONLINE:
        order = rr.online_order
        paid_online = order.payment_status == "PAID"
        name, phone = order.ship_name, order.ship_phone
        if to_wallet:
            method = RefundMethod.WALLET
        elif order.payment_method == "COD":
            method = RefundMethod.CASH  # rider / accountant hands cash back
        else:
            method = RefundMethod.GATEWAY if paid_online else RefundMethod.CASH
        if method == RefundMethod.WALLET:
            c = rr.customer
            c.wallet_balance += amount
            c.save(update_fields=["wallet_balance"])
            Refund.objects.create(return_request=rr, online_order=order, amount=amount, method=method, done=True,
                                  done_at=now, done_by=user, to_name=name, to_phone=phone, note="Added to store wallet")
        else:
            Refund.objects.create(return_request=rr, online_order=order, amount=amount, method=method,
                                  to_name=name, to_phone=phone)
        return
    sale = rr.sale  # counter sale: cash back at the till; card / mobile money must be sent back by the accountant
    cash = sale.payment_method == "CASH"
    Refund.objects.create(return_request=rr, amount=amount, method=RefundMethod.CASH if cash else RefundMethod.GATEWAY,
                          done=cash, done_at=now if cash else None, done_by=user if cash else None,
                          to_name=sale.customer_name, to_phone=sale.customer_phone,
                          note=f"Paid by {sale.get_payment_method_display()} {sale.payment_ref}".strip())


@transaction.atomic
def mark_refund_done(refund_id, user, reference=""):
    r = Refund.objects.select_for_update().get(pk=refund_id)
    if r.done:
        raise BusinessError("Already marked as paid.")
    r.done, r.done_at, r.done_by, r.reference = True, timezone.now(), user, reference[:80]
    r.save()
    if r.online_order_id and not r.return_request_id:  # refund of a cancelled, already-paid order
        o = r.online_order
        o.payment_status = "REFUNDED"
        o.save(update_fields=["payment_status"])
    return r
