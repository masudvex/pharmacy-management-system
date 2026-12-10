"""Authenticate WebSocket connections with the same JWT the REST API uses.

The browser connects to  wss://host/ws/events/?token=<access token>
"""
from urllib.parse import parse_qs

from channels.db import database_sync_to_async
from channels.middleware import BaseMiddleware
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser


@database_sync_to_async
def _user_from_token(raw):
    from rest_framework_simplejwt.exceptions import TokenError
    from rest_framework_simplejwt.tokens import AccessToken

    try:
        token = AccessToken(raw)
        user = get_user_model().objects.select_related("branch").get(pk=token["user_id"], is_active=True)
        # Resolve the vendor link here, in sync code, so the async consumer never queries.
        from apps.vendors.models import Vendor

        user.ws_vendor_id = Vendor.objects.filter(user=user, is_active=True).values_list("id", flat=True).first()
        from apps.online.models import Customer

        user.ws_customer_id = Customer.objects.filter(user=user).values_list("id", flat=True).first()
        return user
    except (TokenError, KeyError, get_user_model().DoesNotExist):
        return AnonymousUser()


class JWTAuthMiddleware(BaseMiddleware):
    async def __call__(self, scope, receive, send):
        query = parse_qs(scope.get("query_string", b"").decode())
        token = (query.get("token") or [None])[0]
        scope["user"] = await _user_from_token(token) if token else AnonymousUser()
        return await super().__call__(scope, receive, send)
