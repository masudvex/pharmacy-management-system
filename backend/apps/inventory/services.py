"""All stock changes go through these functions.

Rules enforced here:
  * Stock rows are locked (SELECT ... FOR UPDATE) so two tills can't sell the same last strip.
  * Stock never goes negative (also a database CHECK constraint).
  * Every change writes a StockLedger row.
  * FEFO: stock is always taken from the batch that expires first.
  * Expired batches are never sold or transferred.
  * A real-time "stock.changed" event goes to the branch and head office after commit.
"""
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.exceptions import BusinessError
from apps.core.models import Counter
from apps.core.realtime import HEADOFFICE, _send, branch_group

from .models import Batch, GoodsReceipt, GoodsReceiptLine, Reason, Stock, StockLedger


class InsufficientStock(BusinessError):
    def __init__(self, product, wanted, available):
        super().__init__(
            f"Not enough stock of {product}: wanted {wanted}, available {available}.",
            code="insufficient_stock",
        )


@dataclass
class Allocation:
    stock: Stock
    quantity: int


def sellable_quantity(branch_id, product_id):
    today = timezone.localdate()
    return (
        Stock.objects.filter(
            branch_id=branch_id, batch__product_id=product_id, batch__expiry_date__gt=today
        ).aggregate(q=Sum("quantity"))["q"]
        or 0
    )


def _notify_stock(branch_id, product_ids):
    """Send the new sellable totals for these products at this branch."""
    def build():
        return [
            {"product_id": pid, "branch_id": branch_id, "quantity": sellable_quantity(branch_id, pid)}
            for pid in set(product_ids)
        ]

    def send():
        _send([branch_group(branch_id), HEADOFFICE], "stock.changed", {"items": build()})

    transaction.on_commit(send)


def _write_ledger(stock, change, reason, user, ref_type, ref_id, note):
    StockLedger.objects.create(
        branch_id=stock.branch_id,
        batch_id=stock.batch_id,
        product_id=stock.batch.product_id,
        change=change,
        balance_after=stock.quantity,
        reason=reason,
        ref_type=ref_type,
        ref_id=str(ref_id or ""),
        note=note,
        user=user,
    )


@transaction.atomic
def add_stock(branch_id, batch, quantity, reason, user=None, ref_type="", ref_id="", note=""):
    if quantity <= 0:
        raise BusinessError("Quantity must be positive.")
    stock, _ = Stock.objects.select_for_update().get_or_create(branch_id=branch_id, batch=batch)
    stock.quantity += quantity
    stock.save(update_fields=["quantity", "updated_at"])
    _write_ledger(stock, quantity, reason, user, ref_type, ref_id, note)
    _notify_stock(branch_id, [batch.product_id])
    return stock


@transaction.atomic
def remove_from_stock_row(stock, quantity, reason, user=None, ref_type="", ref_id="", note=""):
    """Take `quantity` from an already-locked Stock row."""
    if quantity <= 0:
        raise BusinessError("Quantity must be positive.")
    if stock.quantity < quantity:
        raise InsufficientStock(stock.batch.product, quantity, stock.quantity)
    stock.quantity -= quantity
    stock.save(update_fields=["quantity", "updated_at"])
    _write_ledger(stock, -quantity, reason, user, ref_type, ref_id, note)
    _notify_stock(stock.branch_id, [stock.batch.product_id])
    return stock


@transaction.atomic
def allocate_fefo(branch_id, product, quantity):
    """Lock and return the stock rows to take `quantity` from, earliest expiry first."""
    today = timezone.localdate()
    rows = list(
        Stock.objects.select_for_update()
        .select_related("batch", "batch__product")
        .filter(branch_id=branch_id, batch__product=product, batch__expiry_date__gt=today, quantity__gt=0)
        .order_by("batch__expiry_date", "id")
    )
    available = sum(r.quantity for r in rows)
    if available < quantity:
        raise InsufficientStock(product, quantity, available)
    result, remaining = [], quantity
    for row in rows:
        if remaining == 0:
            break
        take = min(row.quantity, remaining)
        result.append(Allocation(stock=row, quantity=take))
        remaining -= take
    return result


@transaction.atomic
def receive_goods(branch, supplier_name, lines, user, supplier_invoice_no="", note=""):
    """
    lines: [{product, batch_no, expiry_date, cost_price, mrp, quantity}]
    Creates batches as needed and adds stock at `branch`.
    """
    if not lines:
        raise BusinessError("A goods receipt needs at least one line.")
    today = timezone.localdate()
    receipt = GoodsReceipt.objects.create(
        code=_next_code("GRN"),
        branch=branch,
        supplier_name=supplier_name,
        supplier_invoice_no=supplier_invoice_no,
        note=note,
        received_by=user,
    )
    for line in lines:
        if line["expiry_date"] <= today:
            raise BusinessError(f"{line['product']} batch {line['batch_no']} is already expired.")
        batch, created = Batch.objects.get_or_create(
            product=line["product"],
            batch_no=line["batch_no"],
            defaults={
                "expiry_date": line["expiry_date"],
                "cost_price": line["cost_price"],
                "mrp": line.get("mrp") or line["product"].mrp,
            },
        )
        if not created and batch.expiry_date != line["expiry_date"]:
            raise BusinessError(
                f"Batch {batch.batch_no} of {batch.product} already exists with expiry {batch.expiry_date}."
            )
        GoodsReceiptLine.objects.create(
            receipt=receipt, batch=batch, quantity=line["quantity"], cost_price=line["cost_price"]
        )
        add_stock(branch.id, batch, line["quantity"], Reason.PURCHASE, user, "GoodsReceipt", receipt.code)
    return receipt


@transaction.atomic
def adjust_stock(branch_id, batch, change, reason, user, note):
    """Manual correction after a count, damage, expiry write-off, etc."""
    if not note:
        raise BusinessError("A reason note is required for stock adjustments.")
    if change > 0:
        return add_stock(branch_id, batch, change, reason, user, "Adjustment", "", note)
    stock = Stock.objects.select_for_update().select_related("batch__product").get(
        branch_id=branch_id, batch=batch
    )
    return remove_from_stock_row(stock, -change, reason, user, "Adjustment", "", note)


def _next_code(prefix):
    return Counter.next_code(prefix)
