"""Attach Playwright to the user's own Chrome running on a StudioWright profile.

Chrome is started as an ordinary process (see :mod:`studiowright.chrome`) and Playwright
connects over CDP with ``no_defaults``, so it adds no emulation of its own. Detaching only
disconnects: Chrome keeps running with its tabs, ready for the next job.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from filelock import FileLock
from filelock import Timeout as LockTimeout
from playwright.async_api import Browser, BrowserContext, Page, Playwright

from studiowright import chrome, paths


async def acquire(lock: FileLock) -> None:
    """Wait for a file lock without a worker thread: a cancelled caller would leave one
    behind that takes the lock later and never gives it back."""
    while True:
        try:
            lock.acquire(timeout=0)
            return
        except LockTimeout:
            await asyncio.sleep(0.1)


@dataclass
class ChromeSession:
    browser: Browser
    context: BrowserContext
    port: int

    def find_page(self, url_prefix: str) -> Page | None:
        return next((p for p in self.context.pages if p.url.startswith(url_prefix)), None)

    async def window_id(self, page: Page) -> int:
        cdp = await self.context.new_cdp_session(page)
        try:
            return int((await cdp.send("Browser.getWindowForTarget"))["windowId"])
        finally:
            await cdp.detach()

    async def _alone(self, page: Page) -> bool:
        """True when no other tab shares this tab's window."""
        mine = await self.window_id(page)
        for other in self.context.pages:
            if other is not page and await self.window_id(other) == mine:
                return False
        return True

    @staticmethod
    async def role_of(page: Page) -> str:
        """The role a tab was opened for (kept in ``window.name``), or "" for the main tab."""
        try:
            name = await page.evaluate("() => window.name || ''")
        except Exception:
            return ""
        return name[3:] if isinstance(name, str) and name.startswith("sw-") else ""

    async def page_for(self, url_prefix: str, role: str = "") -> Page:
        """A tab for ``url_prefix`` in a window of its own.

        Chrome renders only the active tab of each window, and a page that does not render
        never settles, so clicks on it time out. Flow and Flow Music therefore each get
        their own window; a tab that shares a window is replaced by one in a new window.
        ``role`` asks for a separate tab of the same site (say, for downloads that run
        alongside a generation); it keeps its role across navigations.
        """
        for stale in [p for p in self.context.pages if p.url.startswith("chrome-error://")]:
            if len(self.context.pages) > 1:
                await stale.close()
        mine = [p for p in self.context.pages if await self.role_of(p) == role]
        origin = "/".join(url_prefix.split("/")[:3])
        page = (
            next((p for p in mine if p.url.startswith(url_prefix)), None)
            or next((p for p in mine if p.url.startswith(origin)), None)
            or next((p for p in mine if p.url in ("about:blank", "")), None)
        )
        if page is not None:
            if await self._alone(page):
                return page
            await page.close()
        page = await self._new_window()
        if role:
            # Chrome clears window.name when about:blank navigates to another site, so name
            # the tab once it is on the site; same-site navigations keep the name.
            await page.goto(url_prefix, wait_until="domcontentloaded")
            await page.evaluate("(name) => { window.name = name; }", f"sw-{role}")
        return page

    async def _new_window(self) -> Page:
        bounds: dict[str, Any] = {}
        if self.context.pages:
            cdp = await self.context.new_cdp_session(self.context.pages[0])
            try:
                bounds = (await cdp.send("Browser.getWindowForTarget"))["bounds"]
            finally:
                await cdp.detach()
        target: dict[str, Any] = {"url": "about:blank", "newWindow": True}
        if bounds.get("windowState", "normal") == "normal":
            # Open where the existing window is (off-screen when hidden), at its size.
            target.update({k: bounds[k] for k in ("left", "top", "width", "height") if k in bounds})
        browser_cdp = await self.browser.new_browser_cdp_session()
        try:
            async with self.context.expect_page() as created:
                await browser_cdp.send("Target.createTarget", target)
            return await created.value
        finally:
            await browser_cdp.detach()

    async def close_chrome(self) -> None:
        """Close Chrome itself; the next job starts a fresh one."""
        with contextlib.suppress(Exception):  # the connection drops as Chrome closes
            cdp = await self.browser.new_browser_cdp_session()
            await cdp.send("Browser.close")

    async def detach(self) -> None:
        """Disconnect Playwright. Chrome and its tabs stay open."""
        await self.browser.close()


#: Off-screen but not minimized: Chrome keeps rendering the page there.
OFFSCREEN_LEFT = -3000
ONSCREEN_LEFT = 60


async def _window_bounds(session: ChromeSession, page: Page) -> tuple[Any, int, dict[str, Any]]:
    cdp = await session.context.new_cdp_session(page)
    window = await cdp.send("Browser.getWindowForTarget")
    return cdp, window["windowId"], window["bounds"]


async def ensure_rendering(session: ChromeSession, page: Page) -> None:
    """A minimized window freezes the page; un-minimize it off-screen instead."""
    cdp, window_id, bounds = await _window_bounds(session, page)
    try:
        if bounds.get("windowState") == "minimized":
            await cdp.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"windowState": "normal"}},
            )
            await cdp.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"left": OFFSCREEN_LEFT, "top": 40}},
            )
    finally:
        await cdp.detach()


async def place_window(session: ChromeSession, page: Page, *, visible: bool) -> None:
    """Show StudioWright's windows on screen, or keep them running off-screen."""
    done: set[int] = set()
    for tab in [page, *[p for p in session.context.pages if p is not page]]:
        cdp, window_id, bounds = await _window_bounds(session, tab)
        try:
            if window_id in done:
                continue
            done.add(window_id)
            if bounds.get("windowState") != "normal":
                await cdp.send(
                    "Browser.setWindowBounds",
                    {"windowId": window_id, "bounds": {"windowState": "normal"}},
                )
            left = (ONSCREEN_LEFT + 40 * (len(done) - 1)) if visible else OFFSCREEN_LEFT
            await cdp.send(
                "Browser.setWindowBounds",
                {"windowId": window_id, "bounds": {"left": left, "top": 40}},
            )
        finally:
            await cdp.detach()


class DownloadCatcher:
    """Catch the next download Chrome starts and save it into ``folder``.

    Chrome was not launched by Playwright, so Playwright's download events do not fire.
    Chrome's own download events are used instead, only while this catcher is active. The
    download folder is one setting for the whole browser, so catchers of other tabs wait
    their turn, and a download started by another tab is left alone.
    """

    def __init__(self, session: ChromeSession, folder: Path, page: Page) -> None:
        self.session = session
        self.page = page
        self.folder = folder.resolve()  # Chrome cancels downloads into a relative folder
        self.lock = FileLock(
            str(paths.locks_dir() / f"chrome-{session.port}-download.lock"), thread_local=False
        )
        self.frame_id: str | None = None
        self.names: dict[str, str] = {}
        loop = asyncio.get_running_loop()
        self.begun: asyncio.Future[str] = loop.create_future()
        self.finished: asyncio.Future[str] = loop.create_future()
        self._cdp: Any = None

    async def __aenter__(self) -> DownloadCatcher:
        self.folder.mkdir(parents=True, exist_ok=True)
        paths.locks_dir().mkdir(parents=True, exist_ok=True)
        await acquire(self.lock)
        try:
            tab = await self.session.context.new_cdp_session(self.page)
            tree = await tab.send("Page.getFrameTree")
            self.frame_id = tree["frameTree"]["frame"]["id"]
            await tab.detach()
            self._cdp = await self.session.browser.new_browser_cdp_session()
            self._cdp.on("Browser.downloadWillBegin", self._on_begin)
            self._cdp.on("Browser.downloadProgress", self._on_progress)
            await self._cdp.send(
                "Browser.setDownloadBehavior",
                {
                    "behavior": "allowAndName",
                    "downloadPath": str(self.folder),
                    "eventsEnabled": True,
                },
            )
        except BaseException:
            await self.__aexit__()
            raise
        return self

    async def __aexit__(self, *_: object) -> None:
        try:
            if self._cdp is not None:
                with contextlib.suppress(Exception):
                    await self._cdp.send("Browser.setDownloadBehavior", {"behavior": "default"})
                    await self._cdp.detach()
        finally:
            self.lock.release()

    def _on_begin(self, event: dict[str, Any]) -> None:
        if event.get("frameId") not in (None, self.frame_id):
            return
        self.names[event["guid"]] = event.get("suggestedFilename") or event["guid"]
        if not self.begun.done():
            self.begun.set_result(event["guid"])

    def _on_progress(self, event: dict[str, Any]) -> None:
        if self.finished.done() or event.get("guid") not in self.names:
            return
        if event.get("state") == "completed":
            self.finished.set_result(event["guid"])
        elif event.get("state") == "canceled":
            self.finished.set_exception(RuntimeError("Chrome canceled the download"))

    async def started(self, timeout_s: float) -> bool:
        """True once a download has begun; False if none began within ``timeout_s``."""
        try:
            await asyncio.wait_for(asyncio.shield(self.begun), timeout=timeout_s)
            return True
        except TimeoutError:
            return False

    async def saved(self, timeout_s: float) -> Path:
        """Wait for the download to finish and give it its suggested name."""
        guid = await asyncio.wait_for(self.finished, timeout=timeout_s)
        name = self.names[guid]
        target = self.folder / name
        number = 2
        while target.exists():
            target = self.folder / f"{Path(name).stem}-{number}{Path(name).suffix}"
            number += 1
        (self.folder / guid).rename(target)
        return target


async def capture_download(
    session: ChromeSession,
    trigger: Callable[[], Awaitable[None]],
    folder: Path,
    page: Page,
    timeout_s: float = 900,
    start_timeout_s: float | None = None,
) -> Path:
    """Run ``trigger`` and save the download it starts into ``folder``.

    ``start_timeout_s`` bounds the wait for the download to begin, so a click that starts
    nothing fails quickly instead of after ``timeout_s``.
    """
    async with DownloadCatcher(session, folder, page) as catcher:
        await trigger()
        if start_timeout_s is not None and not await catcher.started(start_timeout_s):
            raise TimeoutError(f"no download began within {start_timeout_s:.0f} s")
        return await catcher.saved(timeout_s)


async def attach(playwright: Playwright, profile: str = paths.DEFAULT_PROFILE) -> ChromeSession:
    """Start (or reuse) Chrome on ``profile`` and connect to it."""
    port = chrome.debug_port(profile)
    version = await asyncio.to_thread(chrome.ensure_running, paths.profile_dir(profile), port)
    # The WebSocket address straight away: looking it up over http would honour HTTP_PROXY.
    path = version["webSocketDebuggerUrl"].split(f":{port}", 1)[-1]
    browser = await playwright.chromium.connect_over_cdp(
        f"ws://127.0.0.1:{port}{path}", no_defaults=True
    )
    context = browser.contexts[0] if browser.contexts else await browser.new_context()
    return ChromeSession(browser=browser, context=context, port=port)
