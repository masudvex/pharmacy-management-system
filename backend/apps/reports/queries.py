"""Report queries. Each returns a report dict (see exporters.py).

Where revenue comes from:
  Counter   completed POS sales, by sale date            (revenue = bill total after discount)
  Online    delivered web orders, by delivery date       (revenue = items only, delivery fee excluded)
  Vendor    dispatched wholesale orders, by dispatch date (revenue = invoice total)
Cost = purchase cost of the exact batches sold. Profit = revenue - cost.
Returns are shown as 'Refunded' and are NOT netted out of profit.
"""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, ExpressionWrapper, F, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from apps.accounts.models import Branch
from apps.core.exceptions import BusinessError
from apps.inventory.models import Stock
from apps.online.models import OnlineOrder, OnlineOrderItem
from apps.returns.models import ReturnRequest
from apps.sales.models import Sale, SaleLine, SaleStatus
from apps.vendors.models import OrderStatus as VS
from apps.vendors.models import VendorOrder, VendorOrderItem

ZERO = Decimal(0)
MONEY = DecimalField(max_digits=14, decimal_places=2)


def parse_range(params, default_days=30):
    today = timezone.localdate()
    try:
        end = date.fromisoformat(params.get("to") or "") if params.get("to") else today
        start = date.fromisoformat(params.get("from") or "") if params.get("from") else end - timedelta(days=default_days - 1)
    except ValueError:
        raise BusinessError("Dates must look like 2026-12-31.")
    if start > end:
        raise BusinessError("The 'from' date is after the 'to' date.")
    if (end - start).days > 400:
        raise BusinessError("Please choose a period of 400 days or less.")
    return start, end


def scope_branch(user, params):
    """Returns branch id or None (=all). Branch managers are limited to their own branch."""
    wanted = params.get("branch") or None
    if user.is_head_office:
        return int(wanted) if wanted else None
    if not user.branch_id:
        raise BusinessError("Your login is not linked to a branch.")
    return user.branch_id


def _d(v):
    return v if v is not None else ZERO


def _pct(profit, revenue):
    return (profit / revenue * 100).quantize(Decimal("0.1")) if revenue else None


def channel_data(start, end, branch_id, key):
    """-> {(key_value, channel): {"bills", "revenue", "discount", "cost"}} for all channels in the period."""
    main_id = Branch.main().id
    out = defaultdict(lambda: {"bills": 0, "revenue": ZERO, "discount": ZERO, "cost": ZERO})

    def keyname(day, branch_code, channel):
        return {"day": str(day), "branch": branch_code, "channel": channel}[key]

    # Counter
    sales = Sale.objects.filter(status=SaleStatus.COMPLETED, created_at__date__gte=start, created_at__date__lte=end)
    lines = SaleLine.objects.filter(sale__status=SaleStatus.COMPLETED, sale__created_at__date__gte=start, sale__created_at__date__lte=end)
    if branch_id:
        sales, lines = sales.filter(branch_id=branch_id), lines.filter(sale__branch_id=branch_id)
    for r in sales.annotate(day=TruncDate("created_at")).values("day", "branch__code").annotate(
            bills=Count("id"), revenue=Sum("total"), discount=Sum("discount_amount")):
        o = out[(keyname(r["day"], r["branch__code"], "Counter"), "Counter")]
        o["bills"] += r["bills"]; o["revenue"] += _d(r["revenue"]); o["discount"] += _d(r["discount"])
    for r in lines.annotate(day=TruncDate("sale__created_at")).values("day", "sale__branch__code").annotate(
            cost=Sum(ExpressionWrapper(F("unit_cost") * F("quantity"), output_field=MONEY))):
        out[(keyname(r["day"], r["sale__branch__code"], "Counter"), "Counter")]["cost"] += _d(r["cost"])

    if branch_id and branch_id != main_id:
        return out  # online and vendor sales are fulfilled from the main branch only
    main_code = Branch.objects.get(pk=main_id).code

    # Online
    orders = OnlineOrder.objects.filter(status="DELIVERED", delivered_at__date__gte=start, delivered_at__date__lte=end)
    for r in orders.annotate(day=TruncDate("delivered_at")).values("day").annotate(
            bills=Count("id"), revenue=Sum("subtotal")):
        o = out[(keyname(r["day"], main_code, "Online"), "Online")]
        o["bills"] += r["bills"]; o["revenue"] += _d(r["revenue"])
    items = OnlineOrderItem.objects.filter(line__order__status="DELIVERED", line__order__delivered_at__date__gte=start,
                                           line__order__delivered_at__date__lte=end)
    for r in items.annotate(day=TruncDate("line__order__delivered_at")).values("day").annotate(
            cost=Sum(ExpressionWrapper(F("batch__cost_price") * F("quantity"), output_field=MONEY))):
        out[(keyname(r["day"], main_code, "Online"), "Online")]["cost"] += _d(r["cost"])

    # Vendor
    vo = VendorOrder.objects.filter(status__in=[VS.DISPATCHED, VS.DELIVERED], dispatched_at__date__gte=start, dispatched_at__date__lte=end)
    for r in vo.annotate(day=TruncDate("dispatched_at")).values("day").annotate(bills=Count("id"), revenue=Sum("total")):
        o = out[(keyname(r["day"], main_code, "Vendor"), "Vendor")]
        o["bills"] += r["bills"]; o["revenue"] += _d(r["revenue"])
    vi = VendorOrderItem.objects.filter(line__order__status__in=[VS.DISPATCHED, VS.DELIVERED],
                                        line__order__dispatched_at__date__gte=start, line__order__dispatched_at__date__lte=end)
    for r in vi.annotate(day=TruncDate("line__order__dispatched_at")).values("day").annotate(
            cost=Sum(ExpressionWrapper(F("batch__cost_price") * F("quantity"), output_field=MONEY))):
        out[(keyname(r["day"], main_code, "Vendor"), "Vendor")]["cost"] += _d(r["cost"])
    return out


def _refunded(start, end, branch_id):
    qs = ReturnRequest.objects.filter(status="COMPLETED", completed_at__date__gte=start, completed_at__date__lte=end)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    return _d(qs.aggregate(s=Sum("refund_amount"))["s"])


def sales_summary(user, params):
    start, end = parse_range(params)
    branch_id = scope_branch(user, params)
    key = params.get("group_by", "day")
    if key not in ("day", "branch", "channel"):
        raise BusinessError("group_by must be day, branch or channel.")
    merged = defaultdict(lambda: {"bills": 0, "revenue": ZERO, "discount": ZERO, "cost": ZERO})
    for (k, _channel), v in channel_data(start, end, branch_id, key).items():
        m = merged[k]
        for f in m:
            m[f] += v[f]
    rows = []
    for k in sorted(merged):
        m = merged[k]
        profit = m["revenue"] - m["cost"]
        rows.append({"label": k, **m, "profit": profit, "margin": _pct(profit, m["revenue"])})
    tot = {f: sum((r[f] for r in rows), ZERO if f != "bills" else 0) for f in ("bills", "revenue", "discount", "cost", "profit")}
    tot.update(label="Total", margin=_pct(tot["profit"], tot["revenue"]))
    refunded = _refunded(start, end, branch_id)
    return {
        "title": "Sales and profit",
        "subtitle": f"{start:%d %b %Y} to {end:%d %b %Y} · grouped by {key} · refunds paid in period: {refunded:,.2f} (not deducted below)",
        "columns": [{"key": "label", "label": {"day": "Date", "branch": "Branch", "channel": "Channel"}[key], "type": "text"},
                    {"key": "bills", "label": "Bills", "type": "int"}, {"key": "revenue", "label": "Revenue", "type": "money"},
                    {"key": "discount", "label": "Discount given", "type": "money"}, {"key": "cost", "label": "Cost of goods", "type": "money"},
                    {"key": "profit", "label": "Profit", "type": "money"}, {"key": "margin", "label": "Margin", "type": "pct"}],
        "rows": rows, "totals": tot, "meta": {"refunded": refunded},
    }


def top_products(user, params):
    start, end = parse_range(params)
    branch_id = scope_branch(user, params)
    agg = defaultdict(lambda: {"qty": 0, "revenue": ZERO, "cost": ZERO})
    name = {}

    def add(qs, pid_f, name_f, qty_f, rev_expr, cost_expr):
        for r in qs.values(pid_f, name_f).annotate(qty=Sum(qty_f), revenue=Sum(rev_expr), cost=Sum(cost_expr)):
            a = agg[r[pid_f]]
            a["qty"] += r["qty"] or 0; a["revenue"] += _d(r["revenue"]); a["cost"] += _d(r["cost"])
            name[r[pid_f]] = r[name_f]

    sl = SaleLine.objects.filter(sale__status=SaleStatus.COMPLETED, sale__created_at__date__gte=start, sale__created_at__date__lte=end)
    if branch_id:
        sl = sl.filter(sale__branch_id=branch_id)
    add(sl, "product_id", "product__name", "quantity", "line_total", ExpressionWrapper(F("unit_cost") * F("quantity"), output_field=MONEY))
    if not branch_id or branch_id == Branch.main().id:
        oi = OnlineOrderItem.objects.filter(line__order__status="DELIVERED", line__order__delivered_at__date__gte=start, line__order__delivered_at__date__lte=end)
        add(oi, "line__product_id", "line__product__name", "quantity",
            ExpressionWrapper(F("line__unit_price") * F("quantity"), output_field=MONEY),
            ExpressionWrapper(F("batch__cost_price") * F("quantity"), output_field=MONEY))
        vi = VendorOrderItem.objects.filter(line__order__status__in=[VS.DISPATCHED, VS.DELIVERED], line__order__dispatched_at__date__gte=start, line__order__dispatched_at__date__lte=end)
        add(vi, "line__product_id", "line__product__name", "quantity",
            ExpressionWrapper(F("line__unit_price") * F("quantity"), output_field=MONEY),
            ExpressionWrapper(F("batch__cost_price") * F("quantity"), output_field=MONEY))
    sort = params.get("sort", "revenue")
    if sort not in ("revenue", "qty", "profit"):
        sort = "revenue"
    rows = []
    for pid, a in agg.items():
        profit = a["revenue"] - a["cost"]
        rows.append({"product": name[pid], "qty": a["qty"], "revenue": a["revenue"], "cost": a["cost"], "profit": profit, "margin": _pct(profit, a["revenue"])})
    rows.sort(key=lambda r: r[sort], reverse=True)
    rows = rows[: int(params.get("limit", 100))]
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
    return {
        "title": "Top products", "subtitle": f"{start:%d %b %Y} to {end:%d %b %Y} · sorted by {sort} · all channels",
        "columns": [{"key": "rank", "label": "#", "type": "int"}, {"key": "product", "label": "Product", "type": "text"},
                    {"key": "qty", "label": "Units sold", "type": "int"}, {"key": "revenue", "label": "Revenue", "type": "money"},
                    {"key": "cost", "label": "Cost", "type": "money"}, {"key": "profit", "label": "Profit", "type": "money"},
                    {"key": "margin", "label": "Margin", "type": "pct"}],
        "rows": rows, "totals": None,
    }


def stock_value(user, params):
    branch_id = scope_branch(user, params)
    today = timezone.localdate()
    qs = Stock.objects.filter(quantity__gt=0)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    cost = ExpressionWrapper(F("batch__cost_price") * F("quantity"), output_field=MONEY)
    mrp = ExpressionWrapper(F("batch__mrp") * F("quantity"), output_field=MONEY)
    d30, d90 = today + timedelta(days=30), today + timedelta(days=90)
    rows = []
    for r in qs.values("branch__code", "branch__name").annotate(
            units=Sum("quantity"), cost_value=Sum(cost), mrp_value=Sum(mrp),
            expired=Sum(cost, filter=Q(batch__expiry_date__lte=today)),
            d30=Sum(cost, filter=Q(batch__expiry_date__gt=today, batch__expiry_date__lte=d30)),
            d90=Sum(cost, filter=Q(batch__expiry_date__gt=d30, batch__expiry_date__lte=d90))).order_by("branch__code"):
        rows.append({"branch": f"{r['branch__name']} ({r['branch__code']})", "units": r["units"], "cost_value": _d(r["cost_value"]),
                     "mrp_value": _d(r["mrp_value"]), "expired": _d(r["expired"]), "d30": _d(r["d30"]), "d90": _d(r["d90"])})
    tot = {k: sum((r[k] for r in rows), ZERO if k != "units" else 0) for k in ("units", "cost_value", "mrp_value", "expired", "d30", "d90")}
    tot["branch"] = "Total"
    return {
        "title": "Stock value and expiry risk", "subtitle": f"As of {today:%d %b %Y}. Values at purchase cost unless stated.",
        "columns": [{"key": "branch", "label": "Branch", "type": "text"}, {"key": "units", "label": "Units", "type": "int"},
                    {"key": "cost_value", "label": "Value at cost", "type": "money"}, {"key": "mrp_value", "label": "Value at MRP", "type": "money"},
                    {"key": "expired", "label": "Already expired (cost)", "type": "money"}, {"key": "d30", "label": "Expires in 30 days (cost)", "type": "money"},
                    {"key": "d90", "label": "Expires in 31-90 days (cost)", "type": "money"}],
        "rows": rows, "totals": tot,
    }


def day_end(user, params):
    """Cash and sales per cashier and payment method. Use it to close the till."""
    start, end = parse_range(params, default_days=1)
    branch_id = scope_branch(user, params)
    qs = Sale.objects.filter(created_at__date__gte=start, created_at__date__lte=end)
    if branch_id:
        qs = qs.filter(branch_id=branch_id)
    rows = []
    for r in qs.filter(status=SaleStatus.COMPLETED).values("branch__code", "cashier__username", "payment_method").annotate(
            bills=Count("id"), total=Sum("total"), discount=Sum("discount_amount")).order_by("branch__code", "cashier__username", "payment_method"):
        rows.append({"branch": r["branch__code"], "cashier": r["cashier__username"], "method": r["payment_method"], "bills": r["bills"],
                     "total": _d(r["total"]), "discount": _d(r["discount"])})
    voids = qs.filter(status=SaleStatus.VOIDED).aggregate(n=Count("id"), t=Sum("total"))
    tot = {"branch": "Total", "bills": sum(r["bills"] for r in rows), "total": sum((r["total"] for r in rows), ZERO), "discount": sum((r["discount"] for r in rows), ZERO)}
    cash = sum((r["total"] for r in rows if r["method"] == "CASH"), ZERO)
    return {
        "title": "Day-end cash and sales", "subtitle": f"{start:%d %b %Y} to {end:%d %b %Y} · cash that should be in the till: {cash:,.2f} · voided bills: {voids['n']} ({_d(voids['t']):,.2f})",
        "columns": [{"key": "branch", "label": "Branch", "type": "text"}, {"key": "cashier", "label": "Cashier", "type": "text"},
                    {"key": "method", "label": "Payment", "type": "text"}, {"key": "bills", "label": "Bills", "type": "int"},
                    {"key": "total", "label": "Sales", "type": "money"}, {"key": "discount", "label": "Discounts", "type": "money"}],
        "rows": rows, "totals": tot, "meta": {"cash_expected": cash},
    }


def vendor_dues(user, params):
    from apps.vendors import services as vs
    from apps.vendors.models import Vendor
    rows = []
    for v in Vendor.objects.filter(is_active=True).select_related("group"):
        bal = vs.balance(v.id)
        if bal == 0:
            continue
        a = vs.ageing(v)
        rows.append({"vendor": f"{v.name} ({v.code})", "phone": v.phone, "balance": bal, "limit": v.credit_limit, "current": a["current"],
                     "d1": a["d1_30"], "d31": a["d31_60"], "d60": a["d60_plus"]})
    rows.sort(key=lambda r: (r["d60"], r["d31"], r["d1"]), reverse=True)
    keys = ("balance", "current", "d1", "d31", "d60")
    tot = {k: sum((r[k] for r in rows), ZERO) for k in keys}
    tot["vendor"] = "Total"
    return {
        "title": "Vendor dues and ageing", "subtitle": f"As of {timezone.localdate():%d %b %Y}. Late = days past the due date.",
        "columns": [{"key": "vendor", "label": "Vendor", "type": "text"}, {"key": "phone", "label": "Phone", "type": "text"},
                    {"key": "balance", "label": "Owes", "type": "money"}, {"key": "limit", "label": "Credit limit", "type": "money"},
                    {"key": "current", "label": "Not yet due", "type": "money"}, {"key": "d1", "label": "1-30 days late", "type": "money"},
                    {"key": "d31", "label": "31-60 late", "type": "money"}, {"key": "d60", "label": "60+ late", "type": "money"}],
        "rows": rows, "totals": tot,
    }


def reorder(user, params):
    """Products at or below their reorder level in one branch, with a suggested quantity to request."""
    from apps.catalog.models import Product
    branch_id = scope_branch(user, params) or Branch.main().id
    branch = Branch.objects.get(pk=branch_id)
    today = timezone.localdate()
    inb = Q(batches__stock__branch_id=branch_id, batches__expiry_date__gt=today)
    rows = []
    for p in (Product.objects.filter(is_active=True, reorder_level__gt=0)
              .annotate(qty=Sum("batches__stock__quantity", filter=inb)).order_by("name")):
        q = p.qty or 0
        if q <= p.reorder_level:
            rows.append({"product": f"{p.name} {p.strength}".strip(), "generic": p.generic_name, "qty": q, "level": p.reorder_level,
                         "suggest": p.reorder_level * 2 - q})
    return {
        "title": f"Reorder list: {branch.name}", "subtitle": f"Products at or below reorder level, as of {today:%d %b %Y}. Suggested = twice the reorder level minus stock.",
        "columns": [{"key": "product", "label": "Product", "type": "text"}, {"key": "generic", "label": "Generic", "type": "text"},
                    {"key": "qty", "label": "In stock", "type": "int"}, {"key": "level", "label": "Reorder level", "type": "int"},
                    {"key": "suggest", "label": "Suggested order", "type": "int"}],
        "rows": rows, "totals": None,
    }


def overview(user, params):
    """Numbers for the owner dashboard: today, month so far, 30-day trend, branch ranking, dues, stock."""
    today = timezone.localdate()
    branch_id = scope_branch(user, params)
    month_start = today.replace(day=1)
    start30 = today - timedelta(days=29)
    by_day = defaultdict(lambda: {"revenue": ZERO, "cost": ZERO, "bills": 0})
    for (k, _c), v in channel_data(start30, today, branch_id, "day").items():
        d = by_day[k]
        d["revenue"] += v["revenue"]; d["cost"] += v["cost"]; d["bills"] += v["bills"]
    series = []
    for i in range(30):
        day = start30 + timedelta(days=i)
        d = by_day.get(str(day), {"revenue": ZERO, "cost": ZERO, "bills": 0})
        series.append({"date": str(day), "revenue": d["revenue"], "profit": d["revenue"] - d["cost"], "bills": d["bills"]})

    def total(frm, to, key="revenue"):
        return sum((v[key] for v in channel_data(frm, to, branch_id, "channel").values()), ZERO)

    yesterday = today - timedelta(days=1)
    branches = []
    for (k, _c), v in channel_data(month_start, today, branch_id, "branch").items():
        branches.append((k, v["revenue"]))
    rank = defaultdict(lambda: ZERO)
    for k, rev in branches:
        rank[k] += rev
    out = {
        "today": total(today, today), "yesterday": total(yesterday, yesterday), "month": total(month_start, today),
        "month_profit": total(month_start, today) - total(month_start, today, "cost"),
        "series": series,
        "branches": sorted(({"branch": k, "revenue": v} for k, v in rank.items()), key=lambda r: r["revenue"], reverse=True)[:10],
        "channels": [{"channel": k, "revenue": sum((v["revenue"] for (kk, _), v in channel_data(month_start, today, branch_id, "channel").items() if kk == k), ZERO)} for k in ("Counter", "Online", "Vendor")],
    }
    if user.is_head_office:
        sv = stock_value(user, {})["totals"]
        dues = vendor_dues(user, {})["totals"]
        out.update(stock_cost=sv["cost_value"], expiry_risk=sv["expired"] + sv["d30"], vendor_dues=dues["balance"], vendor_overdue=dues["d1"] + dues["d31"] + dues["d60"])
    return out


REPORTS = {
    "sales-summary": (sales_summary, ("OWNER", "MANAGER_HO", "ACCOUNTANT", "BRANCH_MANAGER"), "Sales and profit"),
    "top-products": (top_products, ("OWNER", "MANAGER_HO", "ACCOUNTANT", "BRANCH_MANAGER"), "Top products"),
    "stock-value": (stock_value, ("OWNER", "MANAGER_HO", "ACCOUNTANT", "BRANCH_MANAGER"), "Stock value and expiry risk"),
    "day-end": (day_end, ("OWNER", "MANAGER_HO", "ACCOUNTANT", "BRANCH_MANAGER"), "Day-end cash and sales"),
    "vendor-dues": (vendor_dues, ("OWNER", "MANAGER_HO", "ACCOUNTANT"), "Vendor dues and ageing"),
    "reorder": (reorder, ("OWNER", "MANAGER_HO", "WAREHOUSE", "BRANCH_MANAGER"), "Reorder list"),
}
