"""Load opening stock per branch and batch from a CSV.

    python manage.py import_stock opening_stock.csv --user owner           # check only
    python manage.py import_stock opening_stock.csv --user owner --apply   # really save

Columns: branch_code, sku, batch_no, expiry_date (YYYY-MM-DD), quantity, cost_price, mrp.
Quantity is ADDED to current stock, so run each file once. Products must be imported first.
"""
import csv
from datetime import date
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import Branch, User
from apps.catalog.models import Product
from apps.inventory import services as inv
from apps.inventory.models import Batch, Reason


class Command(BaseCommand):
    help = "Import opening stock from CSV (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--user", required=True, help="username recorded in the stock ledger")
        parser.add_argument("--apply", action="store_true")

    def handle(self, path, user, apply, **opts):
        try:
            actor = User.objects.get(username=user)
            f = open(path, newline="", encoding="utf-8-sig")
        except (User.DoesNotExist, OSError) as e:
            raise CommandError(str(e))
        branches = {b.code: b for b in Branch.objects.all()}
        errors, count = [], 0
        with f, transaction.atomic():
            for n, row in enumerate(csv.DictReader(f), start=2):
                row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                try:
                    branch = branches[row["branch_code"]]
                    product = Product.objects.get(sku=row["sku"])
                    expiry = date.fromisoformat(row["expiry_date"])
                    qty = int(row["quantity"])
                    batch, _ = Batch.objects.get_or_create(
                        product=product, batch_no=row["batch_no"],
                        defaults=dict(expiry_date=expiry, cost_price=Decimal(row["cost_price"]),
                                      mrp=Decimal(row.get("mrp") or product.mrp)),
                    )
                    if batch.expiry_date != expiry:
                        raise ValueError(f"batch {batch.batch_no} already exists with expiry {batch.expiry_date}")
                    inv.add_stock(branch.id, batch, qty, Reason.ADJUST_PLUS, actor, "Import", path, "Opening stock")
                    count += 1
                except KeyError as e:
                    errors.append(f"line {n}: unknown or missing {e}")
                except Exception as e:  # noqa: BLE001
                    errors.append(f"line {n}: {e}")
            if errors or not apply:
                transaction.set_rollback(True)
        for e in errors:
            self.stdout.write(self.style.ERROR(e))
        if errors:
            raise CommandError(f"{len(errors)} problem rows. Nothing was saved. Fix the file and run again.")
        verb = "Saved" if apply else "Checked OK (nothing saved; add --apply to save)"
        self.stdout.write(self.style.SUCCESS(f"{verb}: {count} stock rows."))
