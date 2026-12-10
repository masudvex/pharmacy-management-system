from channels.generic.websocket import AsyncJsonWebsocketConsumer

from .realtime import HEADOFFICE, branch_group, customer_group, vendor_group


class EventConsumer(AsyncJsonWebsocketConsumer):
    """One socket per logged-in browser tab. Joins the groups the user may see."""

    async def connect(self):
        user = self.scope.get("user")
        if user is None or not user.is_authenticated:
            await self.close(code=4401)
            return
        self.groups_joined = []
        if user.branch_id:
            self.groups_joined.append(branch_group(user.branch_id))
        if user.is_head_office:
            self.groups_joined.append(HEADOFFICE)
        if getattr(user, "ws_customer_id", None):
            self.groups_joined.append(customer_group(user.ws_customer_id))
        if getattr(user, "ws_vendor_id", None):
            self.groups_joined.append(vendor_group(user.ws_vendor_id))
        for group in self.groups_joined:
            await self.channel_layer.group_add(group, self.channel_name)
        await self.accept()
        await self.send_json({"event": "connected", "data": {"groups": self.groups_joined}})

    async def disconnect(self, code):
        for group in getattr(self, "groups_joined", []):
            await self.channel_layer.group_discard(group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        # Simple keep-alive so proxies don't drop idle sockets.
        if content.get("type") == "ping":
            await self.send_json({"event": "pong"})

    async def push_event(self, message):
        await self.send_json({"event": message["event"], "data": message["data"]})
