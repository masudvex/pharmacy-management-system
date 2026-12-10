from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch
from apps.core.exceptions import BusinessError
from apps.core.models import AuditLog, Counter
from apps.core.realtime import HEADOFFICE, branch_group, publish
from apps.inventory import services as inv
from apps.inventory.models import Reason

from .models import Transfer, TransferItem, TransferLine, TransferStatus as S


def _event(transfer, action):
    publish(
        [branch_group(transfer.from_branch_id), branch_group(transfer.to_branch_id), HEADOFFICE],
        "transfer.updated",
        {
            "id": transfer.id,
            "code": transfer.code,
            "status": transfer.status,
            "action": action,
            "from_branch": transfer.from_branch_id,
            "to_branch": transfer.to_branch_id,
        },
    )


def _lock(transfer_id):
    return Transfer.objects.select_for_update().get(pk=transfer_id)


def _require(transfer, *statuses):
    if transfer.status not in statuses:
        raise BusinessError(
            f"Transfer {transfer.code} is {transfer.get_status_display().lower()}; this step is not allowed now.",
            code="bad_status",
        )


@transaction.atomic
def request_transfer(to_branch, lines, user, from_branch=None, note=""):
    """lines: [{product, quantity}]"""
    from_branch = from_branch or Branch.main()
    if from_branch.id == to_branch.id:
        raise BusinessError("A branch cannot request stock from itself.")
    if not lines:
        raise BusinessError("Add at least one product.")
    transfer = Transfer.objects.create(
        code=Counter.next_code("TRF"),
        from_branch=from_branch,
        to_branch=to_branch,
        requested_by=user,
        note=note,
    )
    seen = set()
    for line in lines:
        if line["product"].id in seen:
            raise BusinessError(f"{line['product']} is listed twice.")
        seen.add(line["product"].id)
        TransferLine.objects.create(transfer=transfer, product=line["product"], qty_requested=line["quantity"])
    _event(transfer, "requested")
    return transfer


@transaction.atomic
def approve(transfer_id, user, approved_quantities=None):
    """approved_quantities: {line_id: qty}. Missing lines are approved in full; 0 drops a line."""
    t = _lock(transfer_id)
    _require(t, S.REQUESTED)
    approved_quantities = approved_quantities or {}
    any_left = False
    for line in t.lines.all():
        qty = approved_quantities.get(line.id, line.qty_requested)
        if qty < 0:
            raise BusinessError("Approved quantity cannot be negative.")
        line.qty_approved = qty
        line.save(update_fields=["qty_approved"])
        any_left = any_left or qty > 0
    if not any_left:
        raise BusinessError("Nothing approved. Use reject instead.")
    t.status, t.approved_by, t.approved_at = S.APPROVED, user, timezone.now()
    t.save(update_fields=["status", "approved_by", "approved_at"])
    AuditLog.log(user, "transfer.approve", t, quantities=approved_quantities)
    _event(t, "approved")
    return t


@transaction.atomic
def reject(transfer_id, user, reason=""):
    t = _lock(transfer_id)
    _require(t, S.REQUESTED, S.APPROVED)
    t.status = S.REJECTED
    t.note = (t.note + f" | Rejected: {reason}").strip(" |")[:255]
    t.save(update_fields=["status", "note"])
    AuditLog.log(user, "transfer.reject", t, reason=reason)
    _event(t, "rejected")
    return t


@transaction.atomic
def cancel(transfer_id, user):
    t = _lock(transfer_id)
    _require(t, S.REQUESTED, S.APPROVED)
    t.status = S.CANCELLED
    t.save(update_fields=["status"])
    AuditLog.log(user, "transfer.cancel", t)
    _event(t, "cancelled")
    return t


@transaction.atomic
def dispatch(transfer_id, user):
    """Pick stock FEFO from the sending branch and take it out of that branch's stock."""
    t = _lock(transfer_id)
    _require(t, S.APPROVED)
    for line in t.lines.select_related("product"):
        if not line.qty_approved:
            continue
        for alloc in inv.allocate_fefo(t.from_branch_id, line.product, line.qty_approved):
            inv.remove_from_stock_row(
                alloc.stock, alloc.quantity, Reason.TRANSFER_OUT, user, "Transfer", t.code
            )
            TransferItem.objects.create(line=line, batch=alloc.stock.batch, qty_sent=alloc.quantity)
    t.status, t.dispatched_by, t.dispatched_at = S.DISPATCHED, user, timezone.now()
    t.save(update_fields=["status", "dispatched_by", "dispatched_at"])
    _event(t, "dispatched")
    return t


@transaction.atomic
def receive(transfer_id, user, received=None):
    """received: {item_id: {"quantity": n, "note": "..."}}. Missing items are received in full.

    Short-received quantity is recorded on the item and the transfer is flagged so head office
    can investigate; it is not added to either branch's stock.
    """
    t = _lock(transfer_id)
    _require(t, S.DISPATCHED)
    received = received or {}
    discrepancy = False
    for item in TransferItem.objects.filter(line__transfer=t).select_related("batch"):
        entry = received.get(item.id, {})
        qty = entry.get("quantity", item.qty_sent)
        if qty < 0 or qty > item.qty_sent:
            raise BusinessError(f"Received quantity for batch {item.batch.batch_no} must be 0 to {item.qty_sent}.")
        item.qty_received = qty
        item.receive_note = entry.get("note", "")[:255]
        item.save(update_fields=["qty_received", "receive_note"])
        if qty:
            inv.add_stock(t.to_branch_id, item.batch, qty, Reason.TRANSFER_IN, user, "Transfer", t.code)
        discrepancy = discrepancy or qty != item.qty_sent
    t.status, t.received_by, t.received_at = S.RECEIVED, user, timezone.now()
    t.has_discrepancy = discrepancy
    t.save(update_fields=["status", "received_by", "received_at", "has_discrepancy"])
    if discrepancy:
        AuditLog.log(user, "transfer.discrepancy", t)
    _event(t, "received")
    return t
