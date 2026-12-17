"""The Producer chat's live event stream, read passively.

Since December 2026 the main chat answers over one server-sent-event stream that stays open
as long as the page does, so its body never "arrives". A DevTools session of our own copies
the data as it comes in; nothing is sent or changed.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import re
from typing import Any

from playwright.async_api import CDPSession, Page

from studiowright.music.wire import sse_events

_STREAM = re.compile(r"/__api/mono/conversations/[0-9a-f-]+/stream\b")
_BLOCK_END = re.compile(rb"\r?\n\r?\n")


class ChatStream:
    """Every event of the page's chat streams since :meth:`attach`, oldest first."""

    def __init__(self) -> None:
        self.events: list[tuple[str, Any]] = []
        self._cdp: CDPSession | None = None
        self._rest: dict[str, bytes] = {}
        self._tasks: set[asyncio.Future[None]] = set()

    @property
    def busy(self) -> bool:
        """Whether a turn of the Producer is running, as far as the stream has told."""
        running = False
        for name, data in self.events:
            if name == "snapshot" and isinstance(data, dict):
                running = data.get("run") is not None
            elif name in ("run_started", "run_ended"):
                running = name == "run_started"
        return running

    async def attach(self, page: Page) -> None:
        self._cdp = await page.context.new_cdp_session(page)
        self._cdp.on("Network.responseReceived", self._on_response)
        self._cdp.on("Network.dataReceived", self._on_data)
        await self._cdp.send("Network.enable")

    def _on_response(self, event: dict[str, Any]) -> None:
        if _STREAM.search(event["response"]["url"]):
            self._rest[event["requestId"]] = b""
            task = asyncio.ensure_future(self._copy(event["requestId"]))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    async def _copy(self, request_id: str) -> None:
        assert self._cdp is not None
        with contextlib.suppress(Exception):  # the page may have left already
            started = await self._cdp.send(
                "Network.streamResourceContent", {"requestId": request_id}
            )
            self.feed(request_id, base64.b64decode(started.get("bufferedData", "")))

    def _on_data(self, event: dict[str, Any]) -> None:
        if event["requestId"] in self._rest and event.get("data"):
            self.feed(event["requestId"], base64.b64decode(event["data"]))

    def feed(self, request_id: str, data: bytes) -> None:
        """Add bytes to a stream; events count once they are complete."""
        *blocks, rest = _BLOCK_END.split(self._rest.get(request_id, b"") + data)
        self._rest[request_id] = rest
        for block in blocks:
            self.events.extend(sse_events(block.decode("utf-8", "replace")))
