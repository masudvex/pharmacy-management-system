from celery import shared_task

from apps.core.models import Setting

from . import services


@shared_task
def release_unpaid_orders():
    """Online orders whose payment never completed give their stock back."""
    return services.release_expired_unpaid(int(Setting.get("unpaid_order_minutes", 30)))
