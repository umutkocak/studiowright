"""Drive one Flow project tab through its own UI and read the replies it receives.

Everything here is something a person could do in the page: click, type, choose a file.
Requests are never intercepted or changed; replies are only read, through passive
listeners, to learn ids, signed URLs and status.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import re
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from playwright.async_api import CDPSession, FileChooser, Locator, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

from studiowright.browser import ChromeSession, DownloadCatcher, ensure_rendering
from studiowright.errors import (
    AssetNotFound,
    FlowError,
    GenerationRefused,
    NotDelivered,
    NotReady,
    NotSignedIn,
    PageChanged,
    PartialUpload,
    ProjectNotFound,
    QuotaReached,
    UnusualActivity,
    UpscaleRefused,
)
from studiowright.flow import batchexecute as be
from studiowright.flow import replies, rpc
from studiowright.flow import selectors as s
from studiowright.flow.options import (
    DEFAULT_DURATION,
    LEAVING,
    THINKING_LEVELS,
    Aspect,
    ImageModel,
    ImageOptions,
    VideoMode,
    VideoModel,
    VideoOptions,
    count_pattern,
    duration_pattern,
)
from studiowright.pacing import env_seconds

log = logging.getLogger("studiowright.flow")

FLOW_ROOT = "https://flow.google.com/"
#: Where Flow sends a project id it does not know (``?reason=project``).
NOT_FOUND_PATH = "/404"
#: The image reply until December 2026: one held answer with every image in it.
IMAGE_RPC = "ogiZ0b"
#: The project's media list, loaded with the project page.
LIST_RPC = "Zzl0ze"
#: Server and local clocks may differ a little when telling new media from old.
CLOCK_SLACK_S = 120
UPLOAD_RPC = "maseQ"
#: Submits of the classic layout: images, then text / start frame / ingredients / start+end.
SUBMIT_RPCS = ("Z9cAtf", IMAGE_RPC, "YhhmEf", "eb1hJf", "MZZa6b", "nprQif")
UNUSUAL = "UNUSUAL_ACTIVITY"
#: The direct layout submits through the agent's chat channel instead of an RPC; its answer
#: stream is collected under this name.
CHAT = "agent-chat"
_CHAT_STREAM = re.compile(r"/flowCreationAgent/\w+/channel\?.*\bTYPE=xmlhttp\b")
_REASON = re.compile(r"\b(?:[A-Z]+_)*(?:ERROR|UNUSUAL)_[A-Z_]+\b")
#: Flow lists an accepted job within seconds of that answer.
CHAT_GRACE_S = 60


@dataclass(frozen=True)
class VideoClip:
    media_id: str
    url: str
    workflow_id: str | None = None
    #: ``url`` serves Flow's re-encoded copy; the original's URL could not be had.
    reencoded: bool = False
    #: The original file's size, where Flow's record says.
    size_bytes: int | None = None


#: How long Flow may upscale before the sized download begins.
UPSCALE_START_S = 420
#: The RPC behind a sized (upscaled) download.
UPSCALE_RPC = "SPrCad"

#: The text of failed tiles (Flow writes its reason there), newest first.
SCROLL_TOP_JS = "(sel) => { const g = document.querySelector(sel); if (g) g.scrollTop = 0; }"
FAILED_TILES_JS = r"""
() => [...document.querySelectorAll('mat-icon')]
  .filter((icon) => ['warning', 'warning_amber', 'error', 'error_outline', 'report']
    .includes(icon.textContent.trim()))
  .map((icon) => {
    let card = icon.closest('flow-video-tile, flow-image-tile') || icon.parentElement;
    for (let i = 0; i < 4 && card && card.textContent.trim().length < 40; i++) {
      card = card.parentElement;
    }
    const copy = card.cloneNode(true);
    copy.querySelectorAll('mat-icon, button').forEach((e) => e.remove());
    return copy.textContent.replace(/\s+/g, ' ').trim();
  })
  .filter(Boolean)
"""


def _rpcs(url: str) -> list[str]:
    """The RPC ids a batchexecute request carries; one request can carry several."""
    if "batchexecute" not in url:
        return []
    ids = parse_qs(urlsplit(url).query).get("rpcids", [""])[0]
    return [rpc for rpc in ids.split(",") if rpc]


#: Scroll the grid's own container until ``img[data-media-id=…]`` exists. The grid lists
#: newest first, so ``hint`` (the share of the project's media newer than the target) says
#: where to start; the scan then runs to the end and, if needed, from the top. The mouse
#: wheel stops long before the end of a large project.
SCAN_JS = r"""
async ([selector, scrollerSelector, hint]) => {
  const scroller = document.querySelector(scrollerSelector) || [...document.querySelectorAll('*')]
    .filter((e) => /(auto|scroll)/.test(getComputedStyle(e).overflowY)
      && e.scrollHeight > e.clientHeight + 50)
    .sort((a, b) => b.scrollHeight - a.scrollHeight)[0];
  if (!scroller) return false;
  const pause = (ms) => new Promise((r) => setTimeout(r, ms));
  const look = async () => {
    for (let wait = 0; wait < 6; wait++) {
      const img = document.querySelector(selector);
      if (img) { img.scrollIntoView({block: 'center'}); await pause(200); return true; }
      await pause(60);
    }
    return false;
  };
  const sweep = async (from, until) => {
    scroller.scrollTop = from;
    await pause(250);
    let still = 0;
    for (let step = 0; step < 2000; step++) {
      if (await look()) return true;
      const before = scroller.scrollTop;
      if (until !== null && before >= until) return false;
      scroller.scrollTop = before + scroller.clientHeight * 0.85;
      await pause(120);
      still = scroller.scrollTop === before ? still + 1 : 0;
      if (still >= 2) return false;
    }
    return false;
  };
  const start = hint === null ? 0
    : Math.max(0, hint * scroller.scrollHeight
        - Math.max(4 * scroller.clientHeight, 0.1 * scroller.scrollHeight));
  if (await sweep(start, null)) return true;
  return start > 0 ? sweep(0, start + scroller.clientHeight) : false;
}
"""


#: A grid tile's title (Flow names each medium): the tile's label or, on older grids, its text
#: without icon ligatures or the ellipsis.
TILE_TITLE_JS = r"""
(img) => {
  const tile = img.closest('flow-image-tile, flow-video-tile');
  if (!tile) return null;
  const holder = tile.closest('flow-grid-tile-container');
  const label = holder && holder.getAttribute('aria-label');
  if (label) return label.trim();
  const copy = tile.cloneNode(true);
  copy.querySelectorAll('mat-icon, img').forEach((e) => e.remove());
  const text = copy.textContent.replace(/\s+/g, ' ').replace(/…$/, '').trim();
  return text || null;
}
"""


#: The grid's rendered tiles, top first: ``[media_id, "image" | "video", title]``.
GRID_TILES_JS = r"""
() => {
  const seen = new Set();
  return [...document.querySelectorAll('flow-image-tile, flow-video-tile')].flatMap((tile) => {
    const holder = tile.querySelector('[data-media-id]');
    const id = holder && holder.getAttribute('data-media-id');
    if (!id || seen.has(id)) return [];
    seen.add(id);
    const label = tile.closest('flow-grid-tile-container')?.getAttribute('aria-label')?.trim();
    const copy = tile.cloneNode(true);
    copy.querySelectorAll('mat-icon, img').forEach((e) => e.remove());
    const title = label || copy.textContent.replace(/\s+/g, ' ').replace(/…$/, '').trim() || null;
    return [[id, tile.tagName.toLowerCase() === 'flow-video-tile' ? 'video' : 'image', title]];
  });
}
"""


def _asb_token(src: str) -> str | None:
    match = re.search(r"/asb/([^=?]+)", src)
    return match.group(1) if match else None


@dataclass
class _Reply:
    rpcs: list[str]
    status: int
    chunks: list[bytes] = field(default_factory=list)
    streaming: bool = False
    stream: asyncio.Future[None] | None = None


class ReplyWatch:
    """Collect the bodies of selected batchexecute replies while it is attached to a page.

    Replies are read through a DevTools session of its own that streams each reply's data
    as it arrives. Flow's page cancels some replies once it has read them (a project's media
    list, at times an image reply), and Chrome keeps no body for a cancelled request; read
    the usual way, such a reply looks as if it never came. Requests are never intercepted
    or changed. ``unreadable`` lists wanted replies whose body was lost all the same.
    """

    def __init__(self, page: Page, rpcs: Sequence[str] | None) -> None:
        self.page = page
        #: None means every batchexecute reply, and the agent's answers (``CHAT``).
        self.rpcs = set(rpcs) if rpcs is not None else None
        self.bodies: list[tuple[str, int, str]] = []
        self.unreadable: list[str] = []
        self.changed = asyncio.Event()
        self._cdp: CDPSession | None = None
        self._replies: dict[str, _Reply] = {}
        self._tasks: list[asyncio.Future[None]] = []

    def _wanted(self, rpc: str) -> bool:
        return self.rpcs is None or rpc in self.rpcs

    def _on_response(self, event: dict[str, Any]) -> None:
        url = event["response"]["url"]
        rpcs = [rpc for rpc in _rpcs(url) if self._wanted(rpc)]
        if self.rpcs is None and _CHAT_STREAM.search(url):
            rpcs = [CHAT]
        if not rpcs:
            return
        reply = _Reply(rpcs, event["response"]["status"])
        reply.stream = asyncio.ensure_future(self._stream(event["requestId"], reply))
        self._replies[event["requestId"]] = reply

    async def _stream(self, request_id: str, reply: _Reply) -> None:
        assert self._cdp is not None
        try:
            started = await self._cdp.send(
                "Network.streamResourceContent", {"requestId": request_id}
            )
        except Exception:  # already finished (its body is kept), or an older Chrome
            return
        reply.chunks.insert(0, base64.b64decode(started.get("bufferedData", "")))
        reply.streaming = True

    def _on_data(self, event: dict[str, Any]) -> None:
        reply = self._replies.get(event["requestId"])
        if reply is not None and event.get("data"):
            reply.chunks.append(base64.b64decode(event["data"]))

    def _on_end(self, event: dict[str, Any], finished: bool) -> None:
        reply = self._replies.pop(event["requestId"], None)
        if reply is not None:
            read = self._read(event["requestId"], reply, finished)
            self._tasks.append(asyncio.ensure_future(read))

    async def _read(self, request_id: str, reply: _Reply, finished: bool) -> None:
        assert self._cdp is not None
        if reply.stream is not None:
            await reply.stream
        text: str | None = None
        if reply.streaming:
            text = b"".join(reply.chunks).decode("utf-8", "replace")
        elif finished:
            try:
                body = await self._cdp.send("Network.getResponseBody", {"requestId": request_id})
                text = body["body"]
                if body["base64Encoded"]:
                    text = base64.b64decode(text).decode("utf-8", "replace")
            except Exception as exc:
                log.info("reply %s could not be read: %s", ",".join(reply.rpcs), exc)
        if text is None:
            self.unreadable.extend(reply.rpcs)
        else:
            self.bodies.extend((rpc, reply.status, text) for rpc in reply.rpcs)
        self.changed.set()

    async def __aenter__(self) -> ReplyWatch:
        self._cdp = await self.page.context.new_cdp_session(self.page)
        self._cdp.on("Network.responseReceived", self._on_response)
        self._cdp.on("Network.dataReceived", self._on_data)
        self._cdp.on("Network.loadingFinished", lambda event: self._on_end(event, True))
        self._cdp.on("Network.loadingFailed", lambda event: self._on_end(event, False))
        await self._cdp.send("Network.enable")
        return self

    async def __aexit__(self, *_: object) -> None:
        # Replies that already ended are read before the session goes.
        pending = [task for task in self._tasks if not task.done()]
        if pending:
            await asyncio.wait(pending, timeout=5)
        if self._cdp is not None:
            with contextlib.suppress(Exception):
                await self._cdp.detach()

    async def wait(self, timeout_s: float) -> bool:
        """Wait for the next reply; False on timeout."""
        self.changed.clear()
        try:
            await asyncio.wait_for(self.changed.wait(), timeout=timeout_s)
        except TimeoutError:
            return False
        return True


def _raise_for_refusal(exc: be.RpcError) -> None:
    if any(UNUSUAL in reason for reason in exc.reasons):
        raise UnusualActivity(str(exc)) from exc
    if any("QUOTA" in reason for reason in exc.reasons):
        raise QuotaReached(
            f"the account's quota for this model is used up for now ({exc}); "
            "try another model, or again tomorrow"
        ) from exc
    raise GenerationRefused(str(exc)) from exc


#: A page left open this long, and idle this long, is loaded again before a job. Over 9,000
#: recorded submits the number per hour made no difference, but after hours of idling an open
#: page was refused as "unusual activity" in 14 of 20 clips, against 1 in 20 in a running
#: series; and half of all clips were refused again when the same page was used right after
#: a cooldown.
PAGE_MAX_AGE_S = 20 * 60
PAGE_MAX_IDLE_S = 10 * 60
#: A page that has only just appeared is still loading its scripts, Google's own checks among
#: them. The first submit waits until it has been open this long (2 % of images were refused
#: right after a page load, 0.3 % otherwise).
PAGE_SETTLE_S = 12


def is_stale(loaded_at: float, now: float, last_submit: float, last_refusal: float) -> bool:
    """Whether a page loaded at ``loaded_at`` should be loaded again before submitting."""
    if loaded_at < last_refusal:
        return True
    idle_since = max(loaded_at, last_submit)
    return now - loaded_at > PAGE_MAX_AGE_S and now - idle_since > PAGE_MAX_IDLE_S


class FlowPage:
    def __init__(self, page: Page, project_id: str, session: ChromeSession | None = None) -> None:
        self.page = page
        self.project_id = project_id
        self._session = session
        #: Flow's display names of media, where known (uploads keep their file name), so
        #: the prompt box's picker can find them by search instead of scrolling the grid.
        self.names: dict[str, str] = {}
        #: Where media sit in the newest-first grid (0 top, 1 bottom), where known.
        self.positions: dict[str, float] = {}
        #: Flow's credit balance after the last clip.
        self.credits_left: int | None = None
        #: Set when the generate button is pressed: from then on credits may be spent.
        self.submitted = False

    @property
    def session(self) -> ChromeSession:
        if self._session is None:
            raise RuntimeError("this FlowPage was created without a Chrome session")
        return self._session

    @property
    def url(self) -> str:
        return f"{FLOW_ROOT}project/{self.project_id}"

    @classmethod
    async def open(cls, session: ChromeSession, project_id: str, role: str = "") -> FlowPage:
        """The project page in its own tab; ``role`` gives a second tab (e.g. downloads)."""
        page = await session.page_for(f"{FLOW_ROOT}project/{project_id}", role)
        flow = cls(page, project_id, session)
        await ensure_rendering(session, flow.page)
        # Anything but the project page itself (an edit view left by an interrupted job,
        # say) does not show the grid and prompt box StudioWright works with.
        if flow.page.url.split("?")[0].split("#")[0].rstrip("/") != flow.url:
            await flow.page.goto(flow.url, wait_until="domcontentloaded")
        await flow.ready()
        return flow

    # --- page state -------------------------------------------------------------------
    async def ready(self, timeout_s: float = 30) -> None:
        """Wait for a prompt box StudioWright can drive, in either layout."""
        deadline = time.monotonic() + timeout_s
        while True:
            if urlsplit(self.page.url).path.rstrip("/") == NOT_FOUND_PATH:
                raise ProjectNotFound(
                    f"Flow has no project {self.project_id} for this profile (deleted?); "
                    "make one with `sw project create NAME --use`"
                )
            await self.clear_blockers()
            if await self._shown(s.SETTINGS_BUTTON):
                return
            # The classic layout hides its settings button while its agent is on, and its
            # side panel takes the prompt box away from the page: close it, then switch the
            # agent off.
            if await self._shown(s.AGENT_PANEL_CLOSE):
                await self._click_briefly(s.AGENT_PANEL_CLOSE)
            elif await self.direct() and await self._shown(s.COMPOSER):
                return
            elif await self._shown(s.AGENT_ON):
                await self._click_briefly(s.AGENT_ON)
            if time.monotonic() > deadline:
                if not (await self.page.evaluate(rpc.SESSION_JS))["csrf"]:
                    raise NotSignedIn(
                        "this profile is not signed in to Flow; run `sw stop`, then `sw auth login`"
                    )
                raise PageChanged(f"the Flow project did not become ready ({self.page.url})")
            await asyncio.sleep(0.25)

    async def _shown(self, selector: str) -> bool:
        element = self.page.locator(selector).first
        return bool(await element.count()) and await element.is_visible()

    async def _click_briefly(self, selector: str) -> None:
        """Click what was just shown; it may be gone already (a closing panel, say), which
        the next look at the page notices, so do not wait the default 30 s for it."""
        with contextlib.suppress(PlaywrightTimeout):
            await self.page.locator(selector).first.click(timeout=2000)

    async def clear_blockers(self) -> None:
        for selector in (s.COOKIE_REJECT, s.DIALOG_CLOSE):
            if await self._shown(selector):
                await self.page.locator(selector).first.click()
                await self.page.wait_for_timeout(300)
        for _ in range(8):  # a feature tour has several steps
            if not await self._shown(s.TOUR_BUTTON):
                break
            await self.page.locator(s.TOUR_BUTTON).last.click()
            await self.page.wait_for_timeout(400)

    async def direct(self) -> bool:
        """True in the direct layout, where the prompt box belongs to Flow's agent unless a
        slash command is set: the agent-centric classic box, or the agent's box on its own
        when no side panel could be closed to bring it back. (The classic layout with its
        agent switched on also holds an agent box, inside a plain classic box or in its side
        panel; :meth:`ready` closes that panel and switches that agent off instead.)"""
        if await self.page.locator(s.DIRECT_BOX).count():
            return True
        return bool(await self.page.locator(s.AGENT_BOX).count()) and not (
            await self.page.locator(s.CLASSIC_BOX).count()
        )

    async def _command(self, icon: str | None = None) -> bool:
        """Whether the direct layout's box holds a command (the one with ``icon``)."""
        return await self._shown(s.COMMAND_CHIP + (s.icon(icon) if icon else ""))

    async def _enter_command(self, icon: str) -> None:
        """Direct layout: put ``/image``, ``/video`` or ``/animate`` in the prompt box."""
        if await self._command(icon):
            return
        if await self._command():
            await self.page.locator(s.COMMAND_REMOVE).first.click()
            await self.page.wait_for_timeout(250)
        await self.page.locator(s.COMPOSER).first.click()
        await self.page.keyboard.press("Control+A")
        await self.page.keyboard.press("Backspace")
        await self.page.keyboard.type("/")
        option = self.page.locator(s.COMMAND_OPTION + s.icon(icon)).first
        try:
            await option.wait_for(state="visible", timeout=5000)
            await option.click()
            await self.page.locator(s.SETTINGS_BUTTON).first.wait_for(state="visible", timeout=5000)
        except PlaywrightTimeout as exc:
            raise PageChanged(f"Flow's prompt box offers no direct command ({icon})") from exc
        await self.page.wait_for_timeout(200)

    async def loaded_at(self) -> float:
        """When this page was loaded (seconds since the epoch)."""
        return float(await self.page.evaluate("() => performance.timeOrigin")) / 1000

    async def freshen(self, last_submit: float, last_refusal: float) -> bool:
        """Load a stale page again (see :func:`is_stale`); True when it was."""
        loaded = await self.loaded_at()
        if not is_stale(loaded, time.time(), last_submit, last_refusal):
            log.info("the page is %.0f min old", (time.time() - loaded) / 60)
            return False
        log.info(
            "the page has been open for %.0f min; loading it again", (time.time() - loaded) / 60
        )
        await self.reload()
        return True

    async def reload(self) -> None:
        await self.page.goto(self.url, wait_until="domcontentloaded")
        await self.ready()

    async def attachments(self) -> int:
        return (
            await self.page.locator(s.BOUND_CHIP).count()
            + await self.page.locator(s.MENTION_CHIP).count()
        )

    async def reset(self) -> None:
        """Close popups and empty the prompt box: text and every attached reference."""
        await self.page.keyboard.press("Escape")
        clear = self.page.locator(s.BOX_CLEAR).first
        if await clear.count() and await clear.is_visible():
            await clear.click()
        deadline = time.monotonic() + 3
        while await self.attachments() and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        if await self.attachments():
            await self.reload()

    # --- settings ---------------------------------------------------------------------
    async def _settings_pane(self) -> Locator:
        pane = self.page.locator(s.SETTINGS_PANE)
        for _ in range(4):
            if await pane.count():
                return pane.first
            await self.page.mouse.move(5, 5)
            await self.page.locator(s.SETTINGS_BUTTON).first.click()
            try:
                await pane.first.wait_for(state="visible", timeout=1500)
            except Exception:
                await self.page.wait_for_timeout(300)
        await pane.first.wait_for(state="visible", timeout=3000)
        return pane.first

    async def mode_pane(self, *, image: bool) -> Locator:
        """The settings pane of image or video mode, in either layout."""
        icon = s.MODE_IMAGE if image else s.MODE_VIDEO
        direct = await self.direct()
        if direct:
            await self._enter_command(icon)
        pane = await self._settings_pane()
        if not direct:
            await self._radio(pane, icon=icon)
        return pane

    async def offered_models(self, *, image: bool) -> dict[str, str]:
        """Each model in the menu, with Flow's note beside it (e.g. when it is withdrawn)."""
        pane = await self.mode_pane(image=image)
        await pane.locator(s.MODEL_MENU_BUTTON).first.click()
        items = self.page.locator(s.MENU_ITEM)
        await items.first.wait_for(state="visible", timeout=5000)
        offered: dict[str, str] = {}
        for index in range(await items.count()):
            item = items.nth(index)
            name = item.locator(s.MODEL_LABEL)
            text = await (name.first if await name.count() else item).inner_text()
            note = item.locator(s.MODEL_CAPTION)
            # Some names carry a decorative emoji.
            label = " ".join(re.sub(r"^[^\w]+", "", text).split())
            offered[label] = (
                " ".join((await note.first.inner_text()).split()) if await note.count() else ""
            )
        await self.page.keyboard.press("Escape")
        await self.page.wait_for_timeout(200)
        await self._close_pane()
        return offered

    async def _radio(
        self, pane: Locator, *, icon: str | None = None, text: str | re.Pattern[str] | None = None
    ) -> None:
        radios = pane.locator(s.RADIO)
        target = (
            radios.filter(has=self.page.locator(f"mat-icon:text-is('{icon}')"))
            if icon
            else radios.filter(has_text=text)
        )
        if not await target.count():
            raise PageChanged(f"Flow offers no option {icon or text!r} here")
        await self._check(target.first)

    async def _check(self, radio: Locator) -> None:
        if await radio.get_attribute("aria-checked") != "true":
            await radio.click()
            await self.page.wait_for_timeout(150)

    async def _close_pane(self) -> None:
        """Close the settings pane; one left open would cover the prompt box."""
        for _ in range(3):
            await self.page.keyboard.press("Escape")
            await self.page.wait_for_timeout(200)
            if not await self.page.locator(s.SETTINGS_PANE).count():
                return
            await self.page.mouse.click(5, 5)
            await self.page.wait_for_timeout(150)
        raise PageChanged("Flow's settings pane stayed open; nothing was submitted")

    async def _model(self, pane: Locator, model: ImageModel | VideoModel) -> None:
        label = model.label
        button = pane.locator(s.MODEL_MENU_BUTTON).first
        current = " ".join((await button.inner_text()).replace("arrow_drop_down", "").split())
        if current.endswith(label):
            return
        await button.click()
        # The name has its own element; a caption after it ("removed on 5 Dec") means the
        # entry's whole text no longer ends with the name. Older menus have no such element.
        entries = self.page.locator(s.MENU_ITEM)
        exact = re.compile(rf"^\s*{re.escape(label)}\s*$")
        item = entries.filter(has=self.page.locator(s.MODEL_LABEL).filter(has_text=exact)).or_(
            entries.filter(has_text=re.compile(re.escape(label) + r"\s*$"))
        )
        try:
            await item.first.wait_for(state="visible", timeout=5000)
        except Exception as exc:
            await self.page.keyboard.press("Escape")
            leaving = LEAVING.get(model)
            hint = f"; Flow withdraws it {leaving.on}, use {leaving.successor}" if leaving else ""
            raise FlowError(f"the model {label!r} is not offered on this account{hint}") from exc
        await item.first.click()
        await self.page.wait_for_timeout(200)

    async def _duration(self, pane: Locator, seconds: int) -> None:
        """Pick the clip length: a radio (Veo Lite, Omni 1.1) or the slider (Omni 1.2)."""
        if await pane.locator(s.RADIO).filter(has_text=duration_pattern(seconds)).count():
            await self._radio(pane, text=duration_pattern(seconds))
            return
        slider = pane.locator(s.DURATION_SLIDER).first
        if not await slider.count():
            if seconds == DEFAULT_DURATION:
                return  # Veo without a length choice makes 8 s clips
            raise FlowError(f"this account offers no {seconds} s length for the model")
        shown = pane.locator(s.DURATION_VALUE).first

        async def current() -> int:
            match = re.match(r"\s*(\d+)", await shown.inner_text())
            if match is None:
                raise PageChanged("the duration slider shows no length")
            return int(match.group(1))

        await slider.focus()
        for _ in range(32):
            now = await current()
            if now == seconds:
                return
            await slider.press("ArrowRight" if now < seconds else "ArrowLeft")
            await self.page.wait_for_timeout(80)
            if await current() == now:
                raise FlowError(f"Flow offers no {seconds} s clip; the slider stops at {now} s")
        raise FlowError(f"could not set the clip length to {seconds} s")

    async def aspect_values(self, pane: Locator) -> list[str] | None:
        """The ratios the aspect menu offers ("16:9", ...), or None where Flow still shows
        the aspects as radios. Leaves the menu closed and the pane open."""
        button = pane.locator(s.ASPECT_MENU_BUTTON).first
        if not await button.count():
            return None
        await button.click()
        items = self.page.locator(s.MENU_ITEM_RADIO)
        await items.first.wait_for(state="visible", timeout=5000)
        values = [text.split()[0] for text in await items.all_inner_texts() if text.split()]
        await self.page.keyboard.press("Escape")
        await self.page.wait_for_timeout(200)
        return values

    async def _aspect(self, pane: Locator, aspect: Aspect) -> None:
        """Pick the aspect ratio: a menu for images (since December 2026); video mode and
        older panes use radios."""
        button = pane.locator(s.ASPECT_MENU_BUTTON).first
        if not await button.count():
            if aspect.icon is None:
                raise FlowError(f"Flow offers no aspect {aspect.value!r} here")
            await self._radio(pane, icon=aspect.icon)
            return
        shown = button.locator(s.ASPECT_MENU_VALUE).first
        if await shown.count() and (await shown.inner_text()).strip() == aspect.value:
            return
        await button.click()
        entries = self.page.locator(s.MENU_ITEM_RADIO)
        item = entries.filter(has_text=re.compile(rf"^\s*{re.escape(aspect.value)}(?!\d)"))
        try:
            await item.first.wait_for(state="visible", timeout=5000)
        except Exception as exc:
            await self.page.keyboard.press("Escape")
            raise FlowError(f"Flow offers no aspect {aspect.value!r} here") from exc
        await item.first.click()
        await self.page.wait_for_timeout(200)

    async def _preset(
        self,
        buttons: Locator,
        what: str,
        wanted: str | None,
        default: str | None,
        index: int | None,
    ) -> None:
        """Check a button of a group only some models and accounts have. Flow remembers the
        last choice, so the model's preset is set again when nothing was asked for."""
        value = wanted or default
        if value is None:
            return
        button = (
            buttons.nth(index)
            if index is not None
            else buttons.filter(has_text=re.compile(rf"^\s*{value}\s*$", re.IGNORECASE)).first
        )
        if await button.count():
            await self._check(button)
        elif wanted:
            raise FlowError(f"this account offers no {what} choice for the model")

    async def apply_image_options(self, options: ImageOptions) -> None:
        pane = await self.mode_pane(image=True)
        await self._model(pane, options.model)
        await self._aspect(pane, options.aspect)
        await self._preset(
            pane.locator(s.RADIO),
            "resolution",
            options.resolution,
            options.model.default_resolution,
            None,
        )
        thinking = options.thinking or options.model.default_thinking
        await self._preset(
            pane.locator(s.THINKING_RADIO),
            "thinking",
            options.thinking,
            options.model.default_thinking,
            THINKING_LEVELS.index(thinking) if thinking else None,
        )
        await self._radio(pane, text=count_pattern(options.count))
        await self._close_pane()

    async def apply_video_options(
        self, options: VideoOptions, *, frames: bool = False
    ) -> int | None:
        """Set every video option; returns the credit price the pane shows, if readable.

        ``frames``: the clip has a start frame. The direct layout keeps frames
        (``/animate``) apart from text and ingredients (``/video``).
        """
        direct = await self.direct()
        if direct:
            animate = frames and options.mode is VideoMode.FRAMES
            await self._enter_command(s.MODE_ANIMATE if animate else s.MODE_VIDEO)
        pane = await self._settings_pane()
        if not direct:
            await self._radio(pane, icon=s.MODE_VIDEO)
            await self._radio(pane, icon=options.mode.icon)
        await self._model(pane, options.model)
        await self._aspect(pane, options.aspect)
        if options.resolution:
            await self._radio(pane, text=options.resolution)
        if options.duration:
            await self._duration(pane, options.duration)
        await self._radio(pane, text=count_pattern(options.count))
        await self.page.wait_for_timeout(200)
        price = await self._price(pane)
        await self._close_pane()
        return price

    async def _price(self, pane: Locator) -> int | None:
        link = pane.locator(s.PRICE).first
        if await link.count():
            number = re.search(r"\d+", await link.inner_text())
            if number:
                return int(number.group())
        return credit_price(await pane.inner_text())

    # --- media ------------------------------------------------------------------------
    async def _open_file_chooser(self) -> FileChooser:
        """Ctrl+U opens the upload chooser, but not while the prompt box has focus (there it
        means underline). Leave the box first; fall back to the media picker's upload button."""
        await self.page.keyboard.press("Escape")
        await self.page.evaluate("() => document.activeElement && document.activeElement.blur()")
        try:
            async with self.page.expect_file_chooser(timeout=2500) as chooser_info:
                await self.page.keyboard.press("Control+U")
            return await chooser_info.value
        except PlaywrightTimeout:
            pass
        await self.page.locator(f"{s.PICKER_OPEN}, {s.EMPTY_SLOT}").first.click()
        item = self.page.locator(s.PICKER_UPLOAD).first
        await item.wait_for(state="visible", timeout=5000)
        async with self.page.expect_file_chooser(timeout=8000) as chooser_info:
            await item.click()
        return await chooser_info.value

    async def upload(
        self, files: Sequence[Path], timeout_s: float = 90
    ) -> list[replies.UploadResult]:
        """Upload files through one file chooser, in the order given."""
        log.info("upload %d file(s)", len(files))
        async with ReplyWatch(self.page, [UPLOAD_RPC]) as watch:
            chooser = await self._open_file_chooser()
            await chooser.set_files([str(f) for f in files])
            deadline = time.monotonic() + timeout_s
            while len(watch.bodies) < len(files) and time.monotonic() < deadline:
                if await self.page.locator("[role='dialog']").count():
                    raise FlowError(
                        "Flow is asking for upload consent; answer it once in the Chrome window"
                    )
                await watch.wait(1.0)
        results: list[replies.UploadResult] = []
        for _rpc_id, _status, text in watch.bodies:
            try:
                results.append(replies.upload_result(be.parse_reply(text, UPLOAD_RPC)))
            except be.RpcError as exc:
                _raise_for_refusal(exc)
        if len(results) < len(files):
            raise PartialUpload(f"only {len(results)} of {len(files)} uploads finished", results)
        await self._wait_for_tiles([r.media_id for r in results])
        by_name = {r.name: r for r in results}
        ordered = [by_name.get(Path(f).name) for f in files]
        return [r for r in ordered if r] if all(ordered) else results

    async def _wait_for_tiles(self, media_ids: Sequence[str], timeout_s: float = 60) -> None:
        """Wait until new uploads have their own grid tiles.

        Flow first shows an upload as a "100%" placeholder without its media id, so the
        tile menus (start frame, add to prompt) cannot reach it yet. In a new project the
        placeholder stayed for over 10 s. New tiles appear at the top of the grid.
        """
        started = time.monotonic()
        waiting = list(media_ids)
        while True:
            waiting = [m for m in waiting if not await self.page.locator(s.media_image(m)).count()]
            if not waiting:
                break
            if time.monotonic() - started > timeout_s:
                log.warning("uploads still without a tile after %.0f s: %s", timeout_s, waiting)
                return
            await self.page.evaluate(SCROLL_TOP_JS, s.GRID_SCROLLER)
            await asyncio.sleep(0.5)
        log.info("uploads on the grid after %.1f s", time.monotonic() - started)

    async def _media_img(self, media_id: str) -> Locator:
        """The grid image of ``media_id``, scrolling the grid until it is rendered."""
        img = self.page.locator(s.media_image(media_id)).first
        if await img.count():
            return img
        started = time.monotonic()
        hint = self.positions.get(media_id)
        found = await self.page.evaluate(SCAN_JS, [s.media_image(media_id), s.GRID_SCROLLER, hint])
        if found:
            log.info("found %s on the grid in %.1f s", media_id, time.monotonic() - started)
            if await img.count():
                return img
        raise AssetNotFound(f"media {media_id} is not on the project grid")

    async def _pick_by_name(self, media_id: str, slot: Locator | None = None) -> bool:
        """Attach ``media_id`` from the prompt box's picker by searching its display name.

        Only used when the name is known and unique (uploads are named after their
        content hash), which avoids scrolling a large grid. ``slot`` opens a frame slot's
        picker instead of the add button's. False when the picker does not offer exactly
        one match; nothing is attached then.
        """
        name = self.names.get(media_id)
        if not name:
            return False
        await (slot or self.page.locator(s.PICKER_OPEN).first).click()
        search = self.page.locator(s.PICKER_SEARCH).first
        try:
            await search.wait_for(state="visible", timeout=5000)
        except Exception:
            await self.page.keyboard.press("Escape")
            return False
        await search.fill(name)
        items = self.page.locator(s.PICKER_ITEM).filter(has_text=name)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline and await items.count() != 1:
            await asyncio.sleep(0.2)
        if await items.count() != 1:
            await self.page.keyboard.press("Escape")
            return False
        await self._pick(items.first)
        log.info("attached %s (%s) from the picker", media_id, name)
        return True

    async def _pick(self, item: Locator) -> None:
        """Choose a picker entry. The click usually attaches it and closes the picker; some
        versions only show its details, with an add button that attaches it. Pressing that
        button while the picker is closing fails, so look at the prompt box first."""
        before = await self.attachments()
        await item.click()
        for timeout_s in (2.5, 6.0):
            with contextlib.suppress(FlowError):
                await self._wait_attachments(before + 1, timeout_s)
                return
            with contextlib.suppress(PlaywrightTimeout):
                await self.page.locator(s.PICKER_ADD).first.click(timeout=1500)
        await self._wait_attachments(before + 1)

    async def _tile_menu(self, media_id: str, item_selector: str) -> None:
        img = await self._media_img(media_id)
        tile = img.locator(f"xpath=ancestor::{s.IMAGE_TILE}[1]")
        await img.hover()
        await tile.locator(s.TILE_MENU).first.click()
        item = self.page.locator(item_selector).first
        await item.wait_for(state="visible", timeout=5000)
        await item.click()

    async def _wait_attachments(self, at_least: int, timeout_s: float = 6) -> None:
        deadline = time.monotonic() + timeout_s
        while await self.attachments() < at_least:
            if time.monotonic() > deadline:
                raise PageChanged("the reference did not attach to the prompt box")
            await asyncio.sleep(0.05)

    async def attach_reference(self, media_id: str) -> None:
        log.info("attach reference %s", media_id)
        before = await self.attachments()
        visible = await self.page.locator(s.media_image(media_id)).count()
        if not visible and await self._pick_by_name(media_id):
            await self._wait_attachments(before + 1)
            return
        await self._tile_menu(media_id, s.MENU_ADD_TO_PROMPT)
        await self._wait_attachments(before + 1)

    async def set_start_frame(self, media_id: str) -> None:
        """Animate from this image: switches to video / Frames with it as the start frame."""
        log.info("start frame %s", media_id)
        await self._tile_menu(media_id, s.MENU_ANIMATE)
        await self._wait_attachments(1)

    async def set_end_frame(self, media_id: str) -> None:
        log.info("end frame %s", media_id)
        before = await self.attachments()
        visible = await self.page.locator(s.media_image(media_id)).count()
        if not visible and await self._pick_by_name(media_id, self.page.locator(s.EMPTY_SLOT).last):
            await self._wait_attachments(before + 1)
            return
        img = await self._media_img(media_id)
        # A freshly generated medium's thumbnail can still be loading; give it a moment.
        token = None
        deadline = time.monotonic() + 10
        while token is None:
            token = _asb_token(await img.get_attribute("src") or "")
            if token is None:
                if time.monotonic() > deadline:
                    break
                with contextlib.suppress(Exception):
                    await img.scroll_into_view_if_needed(timeout=1000)
                await asyncio.sleep(0.25)
        title = await img.evaluate(TILE_TITLE_JS)
        if token is None and not title:
            raise AssetNotFound(f"media {media_id} has no thumbnail or title to find it by")
        before = await self.attachments()
        await self.page.locator(s.EMPTY_SLOT).last.click()
        items = self.page.locator(s.PICKER_ITEM)
        await items.first.wait_for(state="visible", timeout=5000)
        if token:
            match = items.filter(has=self.page.locator(f"img[src*='{token}']"))
            # The list comes up before its thumbnails do.
            with contextlib.suppress(PlaywrightTimeout):
                await match.first.wait_for(state="attached", timeout=3000)
        else:
            # No thumbnail to compare: accept the title only when it is unambiguous.
            match = items.filter(has_text=title)
        if not await match.count() and title:
            # The picker lists recent media first; search older ones by their title.
            await self.page.locator(s.PICKER_SEARCH).first.fill(title)
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline and not await match.count():
                await asyncio.sleep(0.2)
        if token is None and await match.count() != 1:
            await self.page.keyboard.press("Escape")
            raise AssetNotFound(f"media {media_id} could not be told apart in the frame picker")
        if not await match.count():
            await self.page.keyboard.press("Escape")
            raise AssetNotFound(f"media {media_id} is not offered in the frame picker")
        await self._pick(match.first)

    # --- generate ---------------------------------------------------------------------
    async def _settle(self) -> None:
        """Let a freshly loaded page finish loading before anything is submitted."""
        with contextlib.suppress(PlaywrightTimeout):
            await self.page.wait_for_load_state("load", timeout=PAGE_SETTLE_S * 1000)
        young = PAGE_SETTLE_S - (time.time() - await self.loaded_at())
        if young > 0:
            log.info("letting the page settle for %.0f s", young)
            await asyncio.sleep(young)

    async def check_attached(self, expected: int) -> None:
        """Nothing is submitted with a frame or reference missing from the prompt box."""
        found = await self.attachments()
        if found != expected:
            raise PageChanged(
                f"the prompt box holds {found} of {expected} references; nothing was submitted"
            )

    async def _type_and_submit(self, prompt: str) -> None:
        if await self.direct() and not await self._command():
            # Without a command the prompt would go to Flow's agent, which plans (and
            # spends) on its own.
            raise PageChanged("Flow's prompt box lost its direct command; nothing was submitted")
        await self._settle()
        composer = self.page.locator(s.COMPOSER).first
        await composer.click()
        await self.page.keyboard.press("Control+End")
        await self.page.keyboard.insert_text(prompt)
        submit = self.page.locator(s.SUBMIT).first
        deadline = time.monotonic() + 5
        while await submit.is_disabled():
            if await self.page.locator(s.CREDITS_WARNING).count():
                raise FlowError("Flow reports there are not enough credits for this generation")
            if time.monotonic() > deadline:
                raise PageChanged("the generate button stayed disabled")
            await asyncio.sleep(0.05)
        self.submitted = True
        await submit.click()

    async def _follow(
        self,
        prompt: str,
        what: str,
        timeout_s: float,
        on_ids: Callable[[list[str]], None] | None = None,
    ) -> tuple[list[replies.MediaRecord], list[replies.ImageResult]]:
        """Submit and follow the new media until Flow reports every one of them done.

        Flow's RPCs differ per layout and mode and change, so new media are recognised by
        shape: any record of this project that appears queued or running after the click, or
        sits in a submit's own reply. Returns them in the order Flow accepted them; the list
        is empty when no readable record came in time. The second list is filled instead by
        the held image reply Flow used until December 2026.
        """
        records: dict[str, replies.MediaRecord] = {}
        done: list[replies.MediaRecord] = []
        async with ReplyWatch(self.page, None) as watch:
            await self._type_and_submit(prompt)
            log.info("%s submitted; following the project's replies", what)
            deadline = time.monotonic() + timeout_s
            seen = 0
            answered: float | None = None
            while time.monotonic() < deadline:
                await watch.wait(2.0)
                for rpc_id, _status, text in watch.bodies[seen:]:
                    seen += 1
                    if rpc_id == CHAT:
                        answered = time.monotonic()
                        reasons = sorted(set(_REASON.findall(text)))
                        if reasons and not records:
                            log.info("refusal in the agent's answer: %s", text[-500:])
                            _raise_for_refusal(be.RpcError(CHAT, None, reasons))
                        continue
                    try:
                        payload = be.parse_reply(text, rpc_id)
                    except be.RpcError as exc:
                        unusual = any(UNUSUAL in reason for reason in exc.reasons)
                        if rpc_id in SUBMIT_RPCS or (unusual and not records):
                            log.info("refusal in %s: %s", rpc_id, exc)
                            _raise_for_refusal(exc)
                        continue
                    except be.MissingReply:
                        continue
                    if rpc_id == IMAGE_RPC:
                        images = replies.image_results(payload)
                        if not images:
                            raise GenerationRefused("Flow answered without any image")
                        return [], images
                    for record in replies.media_records(payload, self.project_id):
                        known = records.get(record.media_id)
                        if known is None:
                            active = record.status in (
                                replies.STATUS_QUEUED,
                                replies.STATUS_RUNNING,
                            )
                            if not active and rpc_id not in SUBMIT_RPCS:
                                continue
                        records[record.media_id] = record
                        if known is None:
                            log.info("%s %s accepted via %s", what, record.media_id, rpc_id)
                            if on_ids is not None:
                                try:
                                    on_ids(list(records))
                                except Exception:
                                    log.exception("could not report accepted media ids")
                        elif known.status != record.status:
                            log.info("%s %s status %s", what, record.media_id, record.status)
                failed = [
                    r
                    for r in records.values()
                    if r.status
                    not in (
                        None,
                        replies.STATUS_QUEUED,
                        replies.STATUS_RUNNING,
                        replies.STATUS_DONE,
                    )
                ]
                done = [r for r in records.values() if r.status == replies.STATUS_DONE]
                if failed and len(failed) + len(done) == len(records):
                    if not done:
                        said = f": {failed[0].error}" if failed[0].error else ""
                        raise GenerationRefused(
                            f"Flow reported the {what} failed (status {failed[0].status})"
                            + (said or await self._failure_reason())
                        )
                    log.warning("%d of %d failed: %s", len(failed), len(records), failed)
                    return done, []
                if records and len(done) == len(records):
                    return done, []
                if answered and not records and time.monotonic() - answered > CHAT_GRACE_S:
                    raise GenerationRefused(
                        f"Flow answered but started no {what}" + await self._failure_reason()
                    )
                lost = any(rpc_id in SUBMIT_RPCS for rpc_id in watch.unreadable)
                if lost and what == "image" and not records:
                    break  # the project's own list still has the image
        if records:
            pending = [i for i, r in records.items() if r not in done]
            late = NotReady(
                f"the {what} was not ready within {timeout_s:.0f} s; "
                f"it may still finish: sw download {' '.join(pending)}"
            )
            late.media_ids = list(records)
            raise late
        return [], []

    async def _failure_reason(self) -> str:
        """Flow writes its reason (a policy refusal, say) on the failed tile."""
        await asyncio.sleep(2)
        with contextlib.suppress(Exception):
            await self.page.evaluate(SCROLL_TOP_JS, s.GRID_SCROLLER)
            reasons = await self.page.evaluate(FAILED_TILES_JS)
            if reasons:
                return f": {reasons[0]}"
        return ""

    async def generate_images(
        self,
        prompt: str,
        count: int = 1,
        timeout_s: float | None = None,
        *,
        on_ids: Callable[[list[str]], None] | None = None,
    ) -> list[replies.ImageResult]:
        """Submit and return the new images.

        If Flow's replies cannot be read in time, the new images are taken from the
        project's media list instead and marked ``recovered``.
        """
        if timeout_s is None:
            timeout_s = env_seconds("STUDIOWRIGHT_IMAGE_TIMEOUT_S", 240)
        before = await self.grid_media_ids()
        submitted = time.time()
        records, held = await self._follow(prompt, "image", timeout_s, on_ids)
        if held:
            return held
        recovered = not records
        if recovered:
            log.warning("no readable image reply; looking for the new image in the project")
            listed = await self.list_media()
            found = replies.new_media(before, listed, submitted - CLOCK_SLACK_S, count)
            records = [replies.MediaRecord(i.media_id, i.media_id, None) for i in found]
        results = []
        for record in records:
            url, reencoded = await self.file_url(record, "image")
            results.append(
                replies.ImageResult(
                    record.media_id,
                    url,
                    record.width,
                    record.height,
                    record.workflow_id,
                    recovered=recovered,
                    reencoded=reencoded,
                    size_bytes=record.size_bytes,
                )
            )
        if not results:
            raise NotReady(
                f"no readable image reply within {timeout_s:.0f} s, "
                "and no new image is in the project"
            )
        return results

    async def grid_media_ids(self) -> set[str]:
        """The media ids of the tiles the grid shows now (the newest, near the top)."""
        return {media_id for media_id, _kind, _title in await self.page.evaluate(GRID_TILES_JS)}

    async def list_media(self) -> list[replies.MediaItem]:
        """The project's media, newest first.

        Read from the list Flow loads with the project page (the page is reloaded for it);
        when that reply is missing, from the grid's tiles near the top instead.
        """
        async with ReplyWatch(self.page, [LIST_RPC]) as watch:
            await self.page.goto(self.url, wait_until="domcontentloaded")
            await self.ready()
            deadline = time.monotonic() + 20
            while not watch.bodies and not watch.unreadable and time.monotonic() < deadline:
                await watch.wait(0.5)
        for _rpc_id, _status, text in watch.bodies:
            try:
                items = replies.project_media(be.parse_reply(text, LIST_RPC), self.project_id)
            except (be.RpcError, be.MissingReply):
                continue
            if items:
                return items
        log.info("no readable media list; reading the grid's tiles instead")
        await self.page.evaluate(SCROLL_TOP_JS, s.GRID_SCROLLER)
        await asyncio.sleep(0.5)
        return [
            replies.MediaItem(media_id, kind, title)
            for media_id, kind, title in await self.page.evaluate(GRID_TILES_JS)
        ]

    async def generate_video(
        self,
        prompt: str,
        timeout_s: float = 600,
        *,
        on_ids: Callable[[list[str]], None] | None = None,
    ) -> list[VideoClip]:
        """Submit and return the finished clip(s).

        ``on_ids`` receives a snapshot whenever a new media id is accepted, before the clip
        is made. Observer errors are logged without interrupting the generation.
        """
        records, _ = await self._follow(prompt, "clip", timeout_s, on_ids)
        if not records:
            raise NotReady(f"the clip was not ready within {timeout_s:.0f} s")
        with contextlib.suppress(Exception):
            self.credits_left = await self.credits()
        clips = []
        for record in records:
            url, reencoded = await self.file_url(record, "video")
            clips.append(
                VideoClip(record.media_id, url, record.workflow_id, reencoded, record.size_bytes)
            )
        return clips

    async def credits(self) -> int | None:
        """The account's credit balance, as the page itself asks for it."""
        return replies.account_credits(await rpc.call(self.page, rpc.CREDITS, []))

    async def medium(self, media_id: str) -> tuple[replies.MediaRecord | None, dict[str, str]]:
        """One medium's record and its signed URLs (``image`` and/or ``video``), asked for the
        way the page does when its download button is pressed."""
        path = f"/project/{self.project_id}"
        try:
            payload = await rpc.call(self.page, rpc.MEDIUM, [media_id], path)
        except (be.RpcError, be.MissingReply) as exc:
            raise AssetNotFound(f"Flow knows no medium {media_id} ({exc})") from exc
        record = next((r for r in replies.media_records(payload) if r.media_id == media_id), None)
        return record, replies.media_urls(payload).get(media_id, {})

    async def file_url(self, record: replies.MediaRecord, kind: str) -> tuple[str, bool]:
        """A finished medium's file: the original's signed URL or, when Flow gives none, its
        re-encoded copy (then True)."""
        problem = "Flow gave no URL for its file"
        for attempt in range(3):
            try:
                _record, urls = await self.medium(record.media_id)
            except FlowError as exc:
                problem = str(exc)
            else:
                if kind in urls:
                    return urls[kind], False
            await asyncio.sleep(1 + attempt)
        copy = replies.served_url(record.url, kind) if record.url else None
        if copy is None:
            missing = NotDelivered(f"{kind} {record.media_id} is done, but {problem}")
            missing.media_ids = [record.media_id]
            raise missing
        log.warning("no original for %s (%s); using Flow's copy", record.media_id, problem)
        return copy, True

    async def rename(self, media_id: str, title: str) -> None:
        """Set one medium's display name through its edit view's title field.

        Flow saves the name on Enter (the grid and the media list show it); the edit view itself
        can keep showing the old name until the project is opened again (seen 2026-10-26).
        """
        await self.page.goto(f"{self.url}/edit/{media_id}", wait_until="domcontentloaded")
        box = self.page.locator(s.EDIT_TITLE).first
        try:
            await box.wait_for(timeout=30_000)
        except PlaywrightTimeout as exc:
            raise AssetNotFound(f"no title field in the edit view of {media_id}") from exc
        await box.click()
        await box.fill(title)
        await box.press("Enter")
        # Give the save request time to leave before the next navigation (the last of a run
        # was lost once when the tab left after 1.5 s), then blur the field as a second save.
        await self.page.wait_for_timeout(2500)
        with contextlib.suppress(Exception):
            await box.blur()
        await self.page.wait_for_timeout(1000)

    async def download_size(
        self, item_id: str, size: str, folder: Path, timeout_s: float = 900, *, back: bool = True
    ) -> Path:
        """Download through the edit view's own menu, e.g. ``2K`` or ``1080p`` (upscaled).

        The size token is the start of the menu entry, which Flow does not translate.
        Upscaling happens in Flow and can take a while before the file arrives.
        """
        # The edit view opens by media id or by workflow id alike.
        await self.page.goto(f"{self.url}/edit/{item_id}", wait_until="domcontentloaded")
        button = self.page.locator(s.EDIT_DOWNLOAD).first
        try:
            await button.wait_for(state="visible", timeout=15_000)
            # The button stays disabled until the edit view has loaded the medium.
            deadline = time.monotonic() + 45
            while await button.is_disabled():
                if time.monotonic() > deadline:
                    raise PageChanged("the download button stayed disabled in the edit view")
                await asyncio.sleep(0.25)
            async with DownloadCatcher(self.session, folder, self.page) as catcher:
                await button.click()
                # Uploads have no size menu: the button saves the original straight away.
                if await catcher.started(2.5):
                    saved = await catcher.saved(timeout_s)
                    if size.upper() in ("1K", "ORIGINAL"):
                        return saved
                    saved.unlink(missing_ok=True)
                    raise FlowError(
                        f"Flow offers no {size} for {item_id}: it downloads only at its own "
                        "size (uploaded images are not upscaled)"
                    )
                entries = self.page.locator(f"{s.OVERLAY} {s.MENU_ITEM}, {s.OVERLAY} button")
                await entries.first.wait_for(state="visible", timeout=5000)
                entry = entries.filter(
                    has_text=re.compile(rf"^\s*{re.escape(size)}(?![0-9A-Za-z])", re.IGNORECASE)
                )
                if not await entry.count():
                    offered = [" ".join(t.split()) for t in await entries.all_inner_texts()]
                    raise FlowError(f"size {size!r} is not offered; Flow offers: {offered}")
                if await entry.first.is_disabled():
                    raise FlowError(f"size {size!r} is not available on this account")
                async with ReplyWatch(self.page, [UPSCALE_RPC]) as upscale:
                    await entry.first.click()
                    # Upscaling runs in Flow first: seconds for an image, minutes for a 4K
                    # clip. Flow can also refuse it, which shows only in the RPC's reply.
                    deadline = time.monotonic() + UPSCALE_START_S
                    while not await catcher.started(1.0):
                        for rpc_id, _status, text in upscale.bodies:
                            try:
                                be.parse_reply(text, rpc_id)
                            except be.RpcError as exc:
                                unusual = any(UNUSUAL in r for r in exc.reasons)
                                why = "unusual activity" if unusual else str(exc)
                                raise UpscaleRefused(
                                    f"Flow refused the {size} upscale of {item_id}: {why}",
                                    unusual,
                                ) from exc
                            except be.MissingReply:
                                continue
                        if time.monotonic() > deadline:
                            raise FlowError(
                                f"Flow did not start the {size} download within {UPSCALE_START_S} s"
                            )
                return await catcher.saved(timeout_s)
        finally:
            # Several downloads in a row skip the (slow, in a large project) grid between them.
            if back:
                await self.page.goto(self.url, wait_until="domcontentloaded")
                await self.ready()

    async def download(self, url: str, target: Path, size_bytes: int | None = None) -> Path:
        """Save a file under its real suffix. A download that is empty, cut short or not a
        media file is tried once more and never left on disk."""
        problem = ""
        for attempt in (1, 2):
            response = await self.page.context.request.get(url)
            body = await response.body()
            suffix = suffix_for(body[:12], "")
            if response.status != 200:
                problem = f"HTTP {response.status}"
            elif not suffix:
                problem = f"{len(body)} bytes that are no image or clip"
            elif size_bytes and len(body) != size_bytes:
                problem = f"{len(body)} of {size_bytes} bytes"
            else:
                target = target.with_suffix(suffix)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(body)
                return target
            log.info("download of %s (try %d): %s", target.name, attempt, problem)
        raise NotDelivered(f"the download of {target.name} failed: {problem}")


_PRICE = re.compile(
    r"(\d+)\s*(?:kredi|credits?|crédits?|créditos?|Kredite?"
    r"|[个個]?\s*(?:点数|點數|积分|積分)|クレジット|크레딧)",
    re.IGNORECASE,
)


def credit_price(pane_text: str) -> int | None:
    """The credit cost the settings pane states, e.g. "uses 12 credits" / "12 kredi"."""
    matches = _PRICE.findall(pane_text)
    return int(matches[-1]) if matches else None


def suffix_for(body_start: bytes, default: str) -> str:
    if body_start[:4] == b"\x89PNG":
        return ".png"
    if body_start[:2] == b"\xff\xd8":
        return ".jpg"
    if body_start[4:8] == b"ftyp":
        return ".mp4"
    if body_start[:4] == b"RIFF" and body_start[8:12] == b"WEBP":
        return ".webp"
    if body_start[:4] == b"GIF8":
        return ".gif"
    return default
