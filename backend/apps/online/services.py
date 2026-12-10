import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch
from apps.core.exceptions import BusinessError
from apps.core.models import AuditLog, Counter, Setting
from apps.core.realtime import HEADOFFICE, branch_group, customer_group, publish
from apps.inventory import services as inv
from apps.inventory.models import Reason
from apps.sales.services import money

from . import gateways
from .models import (OnlineOrder, OnlineOrderItem, OnlineOrderLine, OrderStatus as S, Payment, PayMethod,
                     PayStatus, RxStatus)


def _event(o, action):
    publish([HEADOFFICE, branch_group(Branch.main().id), customer_group(o.customer_id)], "online_order.updated",
            {"id": o.id, "code": o.code, "status": o.status, "action": action, "payment_status": o.payment_status})


def _lock(oid):
    return OnlineOrder.objects.select_for_update().select_related("customer").get(pk=oid)


def delivery_fee_for(subtotal):
    free_above = Decimal(str(Setting.get("free_delivery_above", settings.FREE_DELIVERY_ABOVE)))
    fee = Decimal(str(Setting.get("delivery_fee", settings.DELIVERY_FEE)))
    return Decimal(0) if subtotal >= free_above else fee


@transaction.atomic
def create_order(customer, lines, ship, method, use_wallet=False, prescription=None, note=""):
    """Reserve stock (earliest expiry first) and create the order. Online payments wait for the gateway."""
    if not lines:
        raise BusinessError("Your cart is empty.")
    if method not in gateways.available_methods():
        raise BusinessError("That payment method is not available.")
    main = Branch.main()
    needs_rx = any(l["product"].is_rx for l in lines)
    if needs_rx and not prescription:
        raise BusinessError("Your cart has prescription-only medicine. Please upload the prescription.", code="rx_required")
    order = OnlineOrder.objects.create(
        code=Counter.next_code("WEB"), customer=customer, ship_name=ship["name"], ship_phone=ship["phone"],
        ship_address=ship["address"], note=note[:255], subtotal=0, total=0, payment_method=method,
        rx_status=RxStatus.PENDING if needs_rx else RxStatus.NOT_NEEDED, prescription=prescription if needs_rx else None)
    subtotal, seen = Decimal(0), set()
    for l in lines:
        p, qty = l["product"], l["quantity"]
        if p.id in seen:
            raise BusinessError(f"{p} is in your cart twice.")
        seen.add(p.id)
        line = OnlineOrderLine.objects.create(order=order, product=p, quantity=qty, unit_price=p.mrp)
        for alloc in inv.allocate_fefo(main.id, p, qty):
            inv.remove_from_stock_row(alloc.stock, alloc.quantity, Reason.ONLINE_SALE, None, "OnlineOrder", order.code)
            OnlineOrderItem.objects.create(line=line, batch=alloc.stock.batch, quantity=alloc.quantity)
        subtotal += money(p.mrp * qty)
    fee = delivery_fee_for(subtotal)
    total = subtotal + fee
    wallet = Decimal(0)
    if use_wallet:
        c = type(customer).objects.select_for_update().get(pk=customer.pk)
        wallet = min(c.wallet_balance, total)
        c.wallet_balance -= wallet
        c.save(update_fields=["wallet_balance"])
    order.subtotal, order.delivery_fee, order.total, order.wallet_used = subtotal, fee, total, wallet
    payable = total - wallet
    if method != PayMethod.COD and payable > 0:
        order.status = S.PENDING_PAYMENT
    elif method != PayMethod.COD:
        order.payment_status = PayStatus.PAID  # wallet covered everything
    order.save()
    _event(order, "placed")
    return order


@transaction.atomic
def start_payment(order_id):
    o = _lock(order_id)
    if o.status != S.PENDING_PAYMENT:
        raise BusinessError("This order does not need payment.")
    amount = o.total - o.wallet_used
    pay = Payment.objects.create(order=o, method=o.payment_method, amount=amount, tran_id=f"{o.code}-{uuid.uuid4().hex[:8]}")
    url, ref, raw = gateways.start(pay, o)
    pay.gateway_ref, pay.raw = ref, raw if isinstance(raw, dict) else {}
    pay.save(update_fields=["gateway_ref", "raw"])
    return url, pay


@transaction.atomic
def settle_payment(tran_id, ok, gateway_ref="", raw=None):
    """Called after the gateway confirmed (server to server) that a payment succeeded or failed. Safe to call twice."""
    pay = Payment.objects.select_for_update().get(tran_id=tran_id)
    o = _lock(pay.order_id)
    if pay.status == PayStatus.PAID:
        return o
    pay.raw = raw or pay.raw
    if ok:
        pay.status, pay.paid_at, pay.gateway_ref = PayStatus.PAID, timezone.now(), gateway_ref or pay.gateway_ref
        pay.save()
        if o.status == S.PENDING_PAYMENT:
            o.status, o.payment_status = S.PLACED, PayStatus.PAID
            o.save(update_fields=["status", "payment_status"])
            _event(o, "paid")
        elif o.status == S.CANCELLED:  # paid after we gave the stock back: needs a manual refund
            _refund_cancelled_paid(o, pay.amount, "Paid after the order expired")
    else:
        pay.status = PayStatus.FAILED
        pay.save()
    return o


def _return_stock(o, user):
    for line in o.lines.all():
        for item in line.items.all():
            inv.add_stock(Branch.main().id, item.batch, item.quantity,
                          Reason.ONLINE_VOID, user, "OnlineOrder", o.code)


def _refund_cancelled_paid(o, amount, note):
    from apps.returns.models import Refund, RefundMethod
    Refund.objects.create(online_order=o, amount=amount, method=RefundMethod.GATEWAY, to_name=o.ship_name,
                          to_phone=o.ship_phone, note=note)


@transaction.atomic
def cancel(order_id, user, reason="", failed=False):
    """Cancel before it goes out for delivery. Gives the stock back and the wallet money; a paid order gets a refund task."""
    o = _lock(order_id)
    if o.status not in (S.PENDING_PAYMENT, S.PLACED, S.CONFIRMED, S.PACKED) and not (failed and o.status == S.OUT_FOR_DELIVERY):
        raise BusinessError("This order can no longer be cancelled.", code="bad_status")
    _return_stock(o, user)
    if o.wallet_used:
        c = o.customer
        c.wallet_balance += o.wallet_used
        c.save(update_fields=["wallet_balance"])
    paid = o.payment_status == PayStatus.PAID
    if paid:
        online_paid = o.total - o.wallet_used
        if online_paid > 0 and o.payment_method != PayMethod.COD:
            _refund_cancelled_paid(o, online_paid, "Order cancelled")
    o.status = S.FAILED if failed else S.CANCELLED
    o.cancel_reason = reason[:255]
    o.save(update_fields=["status", "cancel_reason"])
    AuditLog.log(user, "online.cancel", o, reason=reason)
    _event(o, "failed" if failed else "cancelled")
    return o


@transaction.atomic
def release_expired_unpaid(minutes):
    cutoff = timezone.now() - timedelta(minutes=minutes)
    ids = list(OnlineOrder.objects.filter(status=S.PENDING_PAYMENT, created_at__lt=cutoff).values_list("id", flat=True))
    for oid in ids:
        cancel(oid, None, "Payment not completed in time")
    return len(ids)


# ------------------------------------------------------------------ staff workflow
def _step(order_id, user, allowed, new_status, action, extra=None):
    o = _lock(order_id)
    if o.status not in allowed:
        raise BusinessError(f"Order {o.code} is {o.get_status_display().lower()}; this step is not allowed now.", code="bad_status")
    o.status, o.handled_by = new_status, user
    for k, v in (extra or {}).items():
        setattr(o, k, v)
    o.save()
    _event(o, action)
    return o


@transaction.atomic
def approve_rx(order_id, user, note=""):
    o = _lock(order_id)
    if o.rx_status != RxStatus.PENDING:
        raise BusinessError("No prescription is waiting for approval on this order.")
    o.rx_status, o.rx_note, o.handled_by = RxStatus.APPROVED, note[:255], user
    o.save(update_fields=["rx_status", "rx_note", "handled_by"])
    AuditLog.log(user, "online.rx_approve", o)
    _event(o, "rx_approved")
    return o


@transaction.atomic
def reject_rx(order_id, user, note=""):
    o = _lock(order_id)
    if o.rx_status != RxStatus.PENDING:
        raise BusinessError("No prescription is waiting for approval on this order.")
    o.rx_status, o.rx_note = RxStatus.REJECTED, note[:255]
    o.save(update_fields=["rx_status", "rx_note"])
    return cancel(order_id, user, f"Prescription rejected: {note}")


@transaction.atomic
def confirm(order_id, user):
    o = _lock(order_id)
    if o.rx_status in (RxStatus.PENDING, RxStatus.REJECTED):
        raise BusinessError("A pharmacist must approve the prescription first.", code="rx_pending")
    return _step(order_id, user, (S.PLACED,), S.CONFIRMED, "confirmed")


@transaction.atomic
def pack(order_id, user):
    return _step(order_id, user, (S.CONFIRMED,), S.PACKED, "packed")


@transaction.atomic
def dispatch(order_id, user, rider):
    return _step(order_id, user, (S.PACKED,), S.OUT_FOR_DELIVERY, "out_for_delivery", {"rider": rider})


@transaction.atomic
def deliver(order_id, user, cash_collected=None):
    """Rider or staff marks delivered. For cash on delivery, the cash collected must match what was due."""
    o = _lock(order_id)
    if o.status != S.OUT_FOR_DELIVERY:
        raise BusinessError("This order is not out for delivery.", code="bad_status")
    due = o.amount_due_on_delivery
    if due:
        if cash_collected is None or money(cash_collected) != money(due):
            raise BusinessError(f"Collect exactly {money(due)} in cash on delivery.", code="cod_amount")
        o.payment_status = PayStatus.PAID
    o.status, o.delivered_at, o.handled_by = S.DELIVERED, timezone.now(), user
    o.save()
    _event(o, "delivered")
    return o
