import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("pharmacy")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

app.conf.beat_schedule = {
    # Every night just after midnight (Asia/Dhaka): alert on expired / near-expiry batches.
    "expiry-scan": {
        "task": "apps.inventory.tasks.expiry_scan",
        "schedule": crontab(hour=0, minute=5),
    },
    # Every hour: check branch stock against reorder levels.
    "low-stock-scan": {
        "task": "apps.inventory.tasks.low_stock_scan",
        "schedule": crontab(minute=0),
    },
    # Every 5 minutes: free the stock of online orders whose card/mobile payment was never completed.
    "release-unpaid-orders": {
        "task": "apps.online.tasks.release_unpaid_orders",
        "schedule": crontab(minute="*/5"),
    },
    # Every morning: remind vendors with overdue dues and flag them for head office.
    "vendor-overdue-scan": {
        "task": "apps.vendors.tasks.overdue_scan",
        "schedule": crontab(hour=9, minute=0),
    },
}
