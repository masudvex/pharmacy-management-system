"""Load demo data so you can try the system right away.

    python manage.py seed_demo

Creates: main branch + 3 branches, one login per role, 40 products with batches,
stock at the main branch and some at each branch. All demo passwords: demo1234
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Branch, Role, User
from apps.catalog.models import Category, DosageForm, Manufacturer, Product
from apps.inventory import services as inv
from apps.inventory.models import Reason
from apps.vendors.models import Vendor, VendorGroup
from apps.vendors.services import post_entry
from apps.vendors.models import EntryType

PASSWORD = "demo1234"

PRODUCTS = [
    # name, generic, strength, form, mrp, rx, cold
    ("Napa", "Paracetamol", "500 mg", DosageForm.TABLET, "1.20", False, False),
    ("Napa Extra", "Paracetamol + Caffeine", "500/65 mg", DosageForm.TABLET, "2.50", False, False),
    ("Ace Plus", "Paracetamol + Caffeine", "500/65 mg", DosageForm.TABLET, "2.50", False, False),
    ("Seclo", "Omeprazole", "20 mg", DosageForm.CAPSULE, "5.00", False, False),
    ("Sergel", "Esomeprazole", "20 mg", DosageForm.CAPSULE, "7.00", False, False),
    ("Maxpro", "Esomeprazole", "40 mg", DosageForm.TABLET, "9.00", False, False),
    ("Fexo", "Fexofenadine", "120 mg", DosageForm.TABLET, "8.00", False, False),
    ("Monas", "Montelukast", "10 mg", DosageForm.TABLET, "16.00", True, False),
    ("Azithrocin", "Azithromycin", "500 mg", DosageForm.TABLET, "35.00", True, False),
    ("Zimax", "Azithromycin", "500 mg", DosageForm.TABLET, "40.00", True, False),
    ("Ciprocin", "Ciprofloxacin", "500 mg", DosageForm.TABLET, "15.00", True, False),
    ("Moxacil", "Amoxicillin", "500 mg", DosageForm.CAPSULE, "8.50", True, False),
    ("Flagyl", "Metronidazole", "400 mg", DosageForm.TABLET, "2.00", True, False),
    ("Amdocal", "Amlodipine", "5 mg", DosageForm.TABLET, "6.00", True, False),
    ("Losectil", "Omeprazole", "20 mg", DosageForm.CAPSULE, "5.00", False, False),
    ("Bizoran", "Amlodipine + Olmesartan", "5/20 mg", DosageForm.TABLET, "12.00", True, False),
    ("Comet", "Metformin", "500 mg", DosageForm.TABLET, "4.00", True, False),
    ("Glucomet", "Metformin", "850 mg", DosageForm.TABLET, "5.00", True, False),
    ("Rosuva", "Rosuvastatin", "10 mg", DosageForm.TABLET, "15.00", True, False),
    ("Ecosprin", "Aspirin", "75 mg", DosageForm.TABLET, "0.80", False, False),
    ("Calbo-D", "Calcium + Vitamin D3", "500 mg", DosageForm.TABLET, "9.00", False, False),
    ("Bextram Gold", "Multivitamin", "", DosageForm.TABLET, "10.00", False, False),
    ("Alatrol", "Cetirizine", "10 mg", DosageForm.TABLET, "3.00", False, False),
    ("Tusca Plus", "Dextromethorphan", "100 ml", DosageForm.SYRUP, "85.00", False, False),
    ("Napa Syrup", "Paracetamol", "60 ml", DosageForm.SYRUP, "35.00", False, False),
    ("Orsaline-N", "Oral rehydration salts", "sachet", DosageForm.OTHER, "6.00", False, False),
    ("Antacid Plus", "Aluminium + Magnesium", "200 ml", DosageForm.SUSPENSION, "90.00", False, False),
    ("Neoceptin R", "Ranitidine", "150 mg", DosageForm.TABLET, "3.00", False, False),
    ("Domperon", "Domperidone", "10 mg", DosageForm.TABLET, "3.50", False, False),
    ("Emistat", "Ondansetron", "8 mg", DosageForm.TABLET, "18.00", True, False),
    ("Insulin Mixtard 30", "Human insulin", "10 ml", DosageForm.INJECTION, "450.00", True, True),
    ("Insulatard", "Isophane insulin", "10 ml", DosageForm.INJECTION, "420.00", True, True),
    ("Ventolin Inhaler", "Salbutamol", "100 mcg", DosageForm.INHALER, "320.00", True, False),
    ("Burnol", "Antiseptic cream", "20 g", DosageForm.CREAM, "60.00", False, False),
    ("Betnovate", "Betamethasone", "15 g", DosageForm.CREAM, "75.00", True, False),
    ("Optimox Eye Drop", "Moxifloxacin", "5 ml", DosageForm.DROPS, "150.00", True, False),
    ("Thermometer Digital", "", "", DosageForm.DEVICE, "180.00", False, False),
    ("BP Machine", "", "", DosageForm.DEVICE, "2800.00", False, False),
    ("Savlon Liquid", "Chloroxylenol", "500 ml", DosageForm.OTHER, "180.00", False, False),
    ("Hexisol Hand Rub", "Chlorhexidine + Alcohol", "250 ml", DosageForm.OTHER, "160.00", False, False),
]


class Command(BaseCommand):
    help = "Create demo branches, users, products and stock."

    @transaction.atomic
    def handle(self, *args, **opts):
        if Branch.objects.exists():
            self.stdout.write(self.style.WARNING("Data already exists; seed_demo only runs on an empty database."))
            return
        rnd = random.Random(42)
        today = timezone.localdate()

        main = Branch.objects.create(name="Main Branch (Warehouse)", code="MAIN", is_main=True)
        branches = [
            Branch.objects.create(name="Dhanmondi", code="DHN"),
            Branch.objects.create(name="Mirpur", code="MRP"),
            Branch.objects.create(name="Uttara", code="UTR"),
        ]

        def user(username, role, branch, first):
            u = User(username=username, role=role, branch=branch, first_name=first)
            u.set_password(PASSWORD)
            u.save()
            return u

        owner = user("owner", Role.OWNER, main, "Owner")
        owner.is_staff = owner.is_superuser = True
        owner.save()
        user("homanager", Role.MANAGER_HO, main, "Head Office Manager")
        user("warehouse", Role.WAREHOUSE, main, "Warehouse")
        user("accountant", Role.ACCOUNTANT, main, "Accountant")
        for b in branches:
            user(f"manager_{b.code.lower()}", Role.BRANCH_MANAGER, b, f"{b.name} Manager")
            user(f"cashier_{b.code.lower()}", Role.CASHIER, b, f"{b.name} Cashier")

        cat = Category.objects.create(name="Medicine")
        dev = Category.objects.create(name="Devices & Care")
        makers = [Manufacturer.objects.create(name=n) for n in
                  ("Beximco", "Square", "Incepta", "ACI", "Renata", "Eskayef", "Novo Nordisk")]

        for i, (name, generic, strength, form, mrp, rx, cold) in enumerate(PRODUCTS, start=1):
            mrp = Decimal(mrp)
            product = Product.objects.create(
                sku=f"P{i:05d}", barcode=f"8900000{i:05d}", name=name, generic_name=generic,
                strength=strength, form=form, mrp=mrp, is_rx=rx, is_cold_chain=cold,
                category=dev if form == DosageForm.DEVICE else cat,
                manufacturer=rnd.choice(makers), reorder_level=rnd.choice([20, 30, 50]),
            )
            lines = []
            for n in range(2):
                lines.append({
                    "product": product,
                    "batch_no": f"B{i:03d}{n}",
                    "expiry_date": today + timedelta(days=rnd.choice([25, 70, 200, 400, 700]) + n * 90),
                    "cost_price": (mrp * Decimal("0.82")).quantize(Decimal("0.01")),
                    "mrp": mrp,
                    "quantity": rnd.choice([200, 500, 1000]),
                })
            inv.receive_goods(main, "Opening stock", lines, owner, note="Demo opening stock")

        # Give each branch some stock straight from the main branch (opening balance).
        for b in branches:
            for product in Product.objects.all():
                qty = rnd.choice([0, 10, 25, 60, 120])
                if not qty:
                    continue
                for alloc in inv.allocate_fefo(main.id, product, qty):
                    inv.remove_from_stock_row(alloc.stock, alloc.quantity, Reason.TRANSFER_OUT, owner,
                                              "Opening", b.code)
                    inv.add_stock(b.id, alloc.stock.batch, alloc.quantity, Reason.TRANSFER_IN, owner,
                                  "Opening", b.code)

        gold = VendorGroup.objects.create(name="Gold", discount_pct=18, return_deduction_pct=0)
        silver = VendorGroup.objects.create(name="Silver", discount_pct=14, return_deduction_pct=0)
        for code, name, grp, limit in (("V001", "City Medicine Corner", gold, 200000),
                                       ("V002", "Rahman Pharmacy", silver, 80000),
                                       ("V003", "New Life Drug House", silver, 50000)):
            v = Vendor.objects.create(code=code, name=name, group=grp, credit_limit=limit, payment_terms_days=30,
                                      phone="017000000" + code[-2:])
            u = User(username=f"vendor_{code.lower()}", role=Role.VENDOR, first_name=name)
            u.set_password(PASSWORD)
            u.save()
            v.user = u
            v.save()
        rider = User(username="rider1", role=Role.RIDER, branch=main, first_name="Rider One", phone="01800000001")
        rider.set_password(PASSWORD)
        rider.save()
        from apps.online.models import Customer
        cu = User(username="01711111111", role=Role.CUSTOMER, first_name="Demo Customer")
        cu.set_password(PASSWORD)
        cu.save()
        Customer.objects.create(user=cu, name="Demo Customer", phone="01711111111", address="House 1, Road 2, Dhanmondi, Dhaka")
        v1 = Vendor.objects.get(code="V001")
        post_entry(v1.id, EntryType.OPENING, Decimal("12000"), owner, ref="OPEN", note="Opening balance",
                   due_date=today - timedelta(days=40))

        self.stdout.write(self.style.SUCCESS(
            "Rider: rider1. Customer (shop login): 01711111111. Vendor logins: vendor_v001, vendor_v002, vendor_v003. "
            "Demo data ready. Logins (password demo1234): owner, homanager, warehouse, accountant, "
            "manager_dhn, cashier_dhn, manager_mrp, cashier_mrp, manager_utr, cashier_utr"
        ))
