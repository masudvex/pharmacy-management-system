from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.exceptions import BusinessError
from apps.core.models import AuditLog, Counter, Setting
from apps.core.realtime import HEADOFFICE, branch_group, publish
from apps.inventory import services as inv
from apps.inventory.models import Reason

from .models import PaymentMethod, Sale, SaleLine, SaleStatus

CENT = Decimal("0.01")


def money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def max_discount_pct(user):
    if user.is_superuser:
        return Decimal(100)
    return Decimal(str(Setting.get("max_discount_pct", {}).get(user.role, 0)))


@transaction.atomic
def create_sale(*, branch, cashier, items, discount_amount=0, payment_method=PaymentMethod.CASH,
                paid_amount=None, payment_ref="", customer_name="", customer_phone="",
                client_uuid=None, sold_at=None, offline_ref=""):
    """
    items: [{product, quantity, rx_checked}]
    Prices come from each batch's MRP; stock is taken earliest-expiry first.
    """
    if not items:
        raise BusinessError("The cart is empty.")

    sale = Sale.objects.create(
        invoice_no=Counter.next_code(f"INV-{branch.code}"),
        branch=branch,
        cashier=cashier,
        customer_name=customer_name,
        customer_phone=customer_phone,
        subtotal=0,
        total=0,
        paid_amount=0,
        payment_method=payment_method,
        payment_ref=payment_ref,
        client_uuid=client_uuid,
        is_offline=bool(client_uuid and sold_at),
        offline_ref=offline_ref,
    )

    subtotal = Decimal(0)
    for item in items:
        product, qty = item["product"], item["quantity"]
        if product.is_rx and not item.get("rx_checked"):
            raise BusinessError(f"{product} needs a prescription. Tick 'prescription checked' to sell it.",
                                code="rx_required")
        for alloc in inv.allocate_fefo(branch.id, product, qty):
            batch = alloc.stock.batch
            line_total = money(batch.mrp * alloc.quantity)
            SaleLine.objects.create(
                sale=sale, product=product, batch=batch, quantity=alloc.quantity,
                unit_price=batch.mrp, unit_cost=batch.cost_price, line_total=line_total,
            )
            inv.remove_from_stock_row(alloc.stock, alloc.quantity, Reason.SALE, cashier, "Sale", sale.invoice_no)
            subtotal += line_total

    discount = money(discount_amount or 0)
    if discount < 0 or discount > subtotal:
        raise BusinessError("Discount must be between 0 and the bill amount.")
    if subtotal and discount / subtotal * 100 > max_discount_pct(cashier):
        raise BusinessError(
            f"Discount above {max_discount_pct(cashier)}% needs a manager.", code="discount_limit"
        )

    total = subtotal - discount
    paid = money(paid_amount if paid_amount is not None else total)
    if paid < total:
        raise BusinessError(f"Paid amount {paid} is less than the total {total}.")
    if payment_method != PaymentMethod.CASH and paid != total:
        raise BusinessError("For card / bKash / Nagad the paid amount must equal the total.")
    if payment_method != PaymentMethod.CASH and not payment_ref:
        raise BusinessError("Enter the transaction ID for card / bKash / Nagad payments.")

    sale.subtotal, sale.discount_amount, sale.total = subtotal, discount, total
    sale.paid_amount, sale.change_amount = paid, paid - total
    sale.save()

    if sold_at:
        # created_at is auto_now_add, so set the real sale time with an update
        Sale.objects.filter(pk=sale.pk).update(created_at=sold_at)
        sale.created_at = sold_at
        AuditLog.log(cashier, "sale.offline_sync", sale, offline_ref=offline_ref, sold_at=sold_at.isoformat())

    if discount:
        AuditLog.log(cashier, "sale.discount", sale, amount=str(discount), subtotal=str(subtotal))

    publish(
        [branch_group(branch.id), HEADOFFICE],
        "sale.created",
        {"id": sale.id, "invoice_no": sale.invoice_no, "branch_id": branch.id, "branch_code": branch.code,
         "total": sale.total, "created_at": sale.created_at},
    )
    return sale


@transaction.atomic
def void_sale(sale_id, user, reason):
    """Cancel a same-day sale (wrong item, wrong price) and put the stock back into the same batches."""
    if user.role not in (Role.OWNER, Role.MANAGER_HO, Role.BRANCH_MANAGER) and not user.is_superuser:
        raise BusinessError("Only a manager can void a sale.", code="forbidden")
    if not reason:
        raise BusinessError("A reason is required to void a sale.")
    sale = Sale.objects.select_for_update().get(pk=sale_id)
    if sale.status != SaleStatus.COMPLETED:
        raise BusinessError("This sale is already voided.")
    if timezone.localtime(sale.created_at).date() != timezone.localdate():
        raise BusinessError("Only today's sales can be voided. Use a return for older sales.")
    for line in sale.lines.select_related("batch"):
        inv.add_stock(sale.branch_id, line.batch, line.quantity, Reason.SALE_VOID, user, "Sale", sale.invoice_no)
    sale.status, sale.voided_by, sale.void_reason = SaleStatus.VOIDED, user, reason[:255]
    sale.save(update_fields=["status", "voided_by", "void_reason"])
    AuditLog.log(user, "sale.void", sale, reason=reason)
    publish([branch_group(sale.branch_id), HEADOFFICE], "sale.voided",
            {"id": sale.id, "invoice_no": sale.invoice_no, "branch_id": sale.branch_id, "total": sale.total})
    return sale
