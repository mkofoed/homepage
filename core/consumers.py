"""
WebSocket consumers for real-time features.

- PresenceConsumer: "who's watching" counter per page
- PriceTickerConsumer: live electricity price updates
- GridLiveConsumer: live state of the Danish power system
"""

import json

import structlog
from channels.generic.websocket import AsyncWebsocketConsumer

logger = structlog.get_logger()

PRESENCE_TTL = 3600


class PresenceConsumer(AsyncWebsocketConsumer):
    """
    Tracks how many people are viewing a given page.
    URL: ws/presence/<page>/
    Broadcasts count to everyone in the same page group.
    """

    async def connect(self):
        self.page = self.scope.get("url_route", {}).get("kwargs", {}).get("page", "unknown")
        self.group = f"presence_{self.page}"

        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()
        await self._broadcast_count(delta=1)
        logger.debug("presence_connect", page=self.page)

    async def disconnect(self, close_code):
        await self._broadcast_count(delta=-1)
        await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        pass

    async def presence_update(self, event):
        await self.send(text_data=json.dumps({"count": event["count"]}))

    async def _broadcast_count(self, delta: int):
        from asgiref.sync import sync_to_async

        count = await sync_to_async(_adjust_presence_count)(self.page, delta)
        await self.channel_layer.group_send(self.group, {"type": "presence.update", "count": count})


def _adjust_presence_count(page: str, delta: int) -> int:
    """Atomically adjust a page's viewer count; runs off the event loop."""
    from django.core.cache import cache

    key = f"presence_count_{page}"
    # Redis INCR is atomic, so concurrent connects/disconnects cannot overwrite each other.
    cache.add(key, 0, timeout=PRESENCE_TTL)
    count = cache.incr(key, delta)
    if count < 0:
        count = 0
        cache.set(key, count, timeout=PRESENCE_TTL)
    else:
        cache.touch(key, timeout=PRESENCE_TTL)
    return count


class PriceTickerConsumer(AsyncWebsocketConsumer):
    """
    Streams live electricity price updates to connected dashboard clients.
    URL: ws/prices/?area=DK1
    """

    GROUP = "price_ticker"

    async def connect(self):
        qs = self.scope.get("query_string", b"").decode()
        self.area = "DK1"
        for part in qs.split("&"):
            if part.startswith("area="):
                val = part.split("=", 1)[1]
                if val in ("DK1", "DK2"):
                    self.area = val

        await self.channel_layer.group_add(self.GROUP, self.channel_name)
        await self.accept()
        await self._send_current_price()
        logger.debug("price_ticker_connect", area=self.area)

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.GROUP, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if text_data:
            try:
                data = json.loads(text_data)
                if data.get("area") in ("DK1", "DK2"):
                    self.area = data["area"]
                    await self._send_current_price()
            except json.JSONDecodeError:
                pass

    async def price_update(self, event):
        if event.get("area") == self.area:
            await self.send(
                text_data=json.dumps(
                    {
                        "type": "price_update",
                        "price": event["price"],
                        "spot": event["spot"],
                        "trend_direction": event["trend_direction"],
                        "trend_pct": event["trend_pct"],
                        "color": event["color"],
                        "area": event["area"],
                    }
                )
            )

    async def _send_current_price(self):
        from asgiref.sync import sync_to_async
        from django.utils import timezone

        from dashboard.services.current_price import get_current_price

        ctx = await sync_to_async(get_current_price)(timezone.now(), self.area)
        if ctx:
            await self.send(
                text_data=json.dumps(
                    {
                        "type": "price_update",
                        "price": str(ctx.current_price),
                        "spot": str(ctx.spot_price),
                        "trend_direction": ctx.trend_direction,
                        "trend_pct": str(ctx.trend_pct) if ctx.trend_pct is not None else None,
                        "color": ctx.color,
                        "area": self.area,
                    }
                )
            )


class RequestLifecycleConsumer(AsyncWebsocketConsumer):
    """Streams progress for one UUID-scoped request lifecycle demonstration."""

    async def connect(self):
        self.correlation_id = self.scope["url_route"]["kwargs"]["correlation_id"]

        from .services.request_lifecycle import get_lifecycle_group

        self.group = get_lifecycle_group(self.correlation_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.group, self.channel_name)

    async def lifecycle_progress(self, event):
        await self.send(
            text_data=json.dumps(
                {
                    "stage": event["stage"],
                    "status": event["status"],
                    "detail": event["detail"],
                }
            )
        )


class GridLiveConsumer(AsyncWebsocketConsumer):
    """
    Streams one-minute snapshots of the Danish power system.
    URL: ws/grid/ — receive-only; the Celery beat task pushes each new minute.
    """

    async def connect(self):
        from channels.db import database_sync_to_async

        from dashboard.services.grid import GRID_GROUP, get_grid_snapshot

        await self.channel_layer.group_add(GRID_GROUP, self.channel_name)
        await self.accept()

        snapshot = await database_sync_to_async(get_grid_snapshot)()
        if snapshot is not None:
            await self.send(text_data=json.dumps({"type": "grid_update", "snapshot": snapshot}))

    async def disconnect(self, close_code):
        from dashboard.services.grid import GRID_GROUP

        await self.channel_layer.group_discard(GRID_GROUP, self.channel_name)

    async def grid_update(self, event):
        await self.send(text_data=json.dumps({"type": "grid_update", "snapshot": event["snapshot"]}))
