"""Publish real-time events to connected browsers through Django Channels.

Events are sent only after the database transaction commits, so a screen never
shows a change that was rolled back.

Groups:
    branch.<id>   everyone logged in at that branch
    headoffice    owner, head-office managers, warehouse, accountants
    vendor.<id>   the logins of one vendor (wholesale buyer)
"""
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
import json

logger = logging.getLogger(__name__)

HEADOFFICE = "headoffice"


def branch_group(branch_id):
    return f"branch.{branch_id}"


def customer_group(customer_id):
    return f"customer.{customer_id}"


def vendor_group(vendor_id):
    return f"vendor.{vendor_id}"


def _send(groups, event, data):
    layer = get_channel_layer()
    if layer is None:
        return
    # Round-trip through JSON so Decimals and dates become plain values.
    payload = json.loads(json.dumps(data, cls=DjangoJSONEncoder))
    for group in set(groups):
        try:
            async_to_sync(layer.group_send)(
                group, {"type": "push.event", "event": event, "data": payload}
            )
        except Exception:  # never let a broken socket layer break a sale
            logger.exception("Failed to publish %s to %s", event, group)


def publish(groups, event, data):
    transaction.on_commit(lambda: _send(groups, event, data))
