"""Import or update products from a CSV file (Excel: Save As -> CSV UTF-8).

    python manage.py import_products products.csv          # check only, changes nothing
    python manage.py import_products products.csv --apply  # really save

Columns: see import_templates/products.csv. Existing SKUs are updated, new SKUs are created.
"""
import csv
from decimal import Decimal, InvalidOperation

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.catalog.models import Category, DosageForm, Manufacturer, Product

YES = {"yes", "y", "true", "1"}


class Command(BaseCommand):
    help = "Import products from CSV (dry run unless --apply)."

    def add_arguments(self, parser):
        parser.add_argument("path")
        parser.add_argument("--apply", action="store_true")

    def handle(self, path, apply, **opts):
        forms = {c[0] for c in DosageForm.choices}
        errors, created, updated = [], 0, 0
        try:
            f = open(path, newline="", encoding="utf-8-sig")
        except OSError as e:
            raise CommandError(str(e))
        with f, transaction.atomic():
            for n, row in enumerate(csv.DictReader(f), start=2):
                row = {k.strip(): (v or "").strip() for k, v in row.items() if k}
                try:
                    if not row.get("sku") or not row.get("name"):
                        raise ValueError("sku and name are required")
                    mrp = Decimal(row.get("mrp") or "x")
                    form = (row.get("form") or "TABLET").upper()
                    if form not in forms:
                        raise ValueError(f"form '{form}' must be one of {sorted(forms)}")
                    cat = Category.objects.get_or_create(name=row["category"])[0] if row.get("category") else None
                    man = Manufacturer.objects.get_or_create(name=row["manufacturer"])[0] if row.get("manufacturer") else None
                    _, was_created = Product.objects.update_or_create(
                        sku=row["sku"],
                        defaults=dict(
                            barcode=row.get("barcode") or None, name=row["name"], generic_name=row.get("generic_name", ""),
                            strength=row.get("strength", ""), form=form, pack_size=row.get("pack_size", ""),
                            unit=row.get("unit") or "pcs", category=cat, manufacturer=man, mrp=mrp,
                            is_rx=row.get("is_rx", "").lower() in YES, is_cold_chain=row.get("is_cold_chain", "").lower() in YES,
                            reorder_level=int(row.get("reorder_level") or 0),
                        ),
                    )
                    created += was_created
                    updated += not was_created
                except (ValueError, InvalidOperation, Exception) as e:  # noqa: BLE001 - report every bad row
                    errors.append(f"line {n}: {e}")
            if errors or not apply:
                transaction.set_rollback(True)
        for e in errors:
            self.stdout.write(self.style.ERROR(e))
        if errors:
            raise CommandError(f"{len(errors)} problem rows. Nothing was saved. Fix the file and run again.")
        verb = "Saved" if apply else "Checked OK (nothing saved; add --apply to save)"
        self.stdout.write(self.style.SUCCESS(f"{verb}: {created} new, {updated} updated."))
