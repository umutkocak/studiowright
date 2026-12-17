"""``sw doctor``: check that every part of Flow's page StudioWright relies on is still there.

Google changes Flow's UI without notice. This finds a moved button before a production run
does. Nothing is submitted, uploaded, renamed or downloaded: menus and panes are opened, read
and closed again, and the project page is reloaded at most twice.
"""

from __future__ import annotations

import re
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from playwright.async_api import Page

from studiowright import paths
from studiowright.flow import selectors as s
from studiowright.flow.options import (
    COUNTS,
    Aspect,
    ImageModel,
    VideoModel,
    VideoOptions,
    count_pattern,
)
from studiowright.flow.page import GRID_TILES_JS, SCROLL_TOP_JS, FlowError, FlowPage

OK, WARN, FAIL = "ok", "warn", "fail"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str = ""
    seconds: float = 0.0


Probe = Callable[[], Awaitable[str | tuple[str, str]]]


@dataclass
class Doctor:
    checks: list[Check] = field(default_factory=list)
    #: The page to photograph when a check fails, once one is open.
    page: Page | None = None
    screenshots: list[str] = field(default_factory=list)

    @property
    def failed(self) -> bool:
        return any(check.status == FAIL for check in self.checks)

    def add(self, name: str, status: str, detail: str) -> None:
        self.checks.append(Check(name, status, detail))

    async def run(self, name: str, probe: Probe) -> bool:
        """Run one check; an exception is a failure. False when the check failed."""
        started = time.monotonic()
        try:
            outcome = await probe()
        except Exception as exc:
            text = str(exc).strip()
            detail = text.splitlines()[0] if text else type(exc).__name__
            self.checks.append(Check(name, FAIL, detail, round(time.monotonic() - started, 1)))
            await self._photograph(name)
            return False
        status, detail = outcome if isinstance(outcome, tuple) else (OK, outcome)
        self.checks.append(Check(name, status, detail, round(time.monotonic() - started, 1)))
        return status != FAIL

    async def _photograph(self, name: str) -> None:
        if self.page is None:
            return
        try:
            paths.incidents_dir().mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            shot = paths.incidents_dir() / f"doctor-{time.strftime('%Y%m%d-%H%M%S')}-{slug}.png"
            await self.page.screenshot(path=str(shot))
            self.screenshots.append(str(shot))
        except Exception:
            pass


def missing_labels(offered: Sequence[str], wanted: Sequence[str]) -> list[str]:
    """Model labels with no menu entry ending in them (entries may start with an icon)."""
    return [
        label
        for label in wanted
        if not any(re.search(re.escape(label) + r"\s*$", entry) for entry in offered)
    ]


async def check_project_page(doctor: Doctor, flow: FlowPage) -> None:
    """Every check that needs the project page; ``flow`` is open and ready."""
    page = flow.page

    async def need(selector: str, what: str, timeout_s: float = 5) -> None:
        try:
            await page.locator(selector).first.wait_for(state="attached", timeout=timeout_s * 1000)
        except Exception as exc:
            raise FlowError(f"{what} is missing ({selector})") from exc

    async def close_popups() -> None:
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(200)
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(250)

    async def prompt_box() -> str:
        await flow._ensure_direct_mode(s.MODE_IMAGE)
        await need(s.COMPOSER, "the prompt text field")
        await need(s.SUBMIT, "the generate button")
        # The picker button is there in image mode; an /animate box has start/end slots.
        await page.locator(s.PICKER_OPEN).first.click(timeout=5000)
        await need(s.PICKER_SEARCH, "the media picker's search field")
        await close_popups()
        return "text field, generate button, media picker with search"

    async def offered_models(mode_icon: str) -> dict[str, str]:
        """Each entry's model name and its caption (e.g. when Flow retires the model)."""
        await flow._ensure_direct_mode(mode_icon)
        pane = await flow._settings_pane()
        if await pane.locator(f"{s.RADIO}{s.icon(mode_icon)}").count():
            await flow._radio(pane, icon=mode_icon)
        await pane.locator(s.MODEL_MENU_BUTTON).first.click()
        items = page.locator(s.MENU_ITEM)
        await items.first.wait_for(state="visible", timeout=5000)
        offered: dict[str, str] = {}
        for index in range(await items.count()):
            item = items.nth(index)
            name = item.locator(s.MODEL_LABEL)
            text = await (name.first if await name.count() else item).inner_text()
            caption = item.locator(s.MODEL_CAPTION)
            note = await caption.first.inner_text() if await caption.count() else ""
            offered[" ".join(text.split())] = " ".join(note.split())
        await close_popups()
        return offered

    async def image_options() -> str:
        await flow._ensure_direct_mode(s.MODE_IMAGE)
        pane = await flow._settings_pane()
        if await pane.locator(f"{s.RADIO}{s.icon(s.MODE_IMAGE)}").count():
            await flow._radio(pane, icon=s.MODE_IMAGE)
        radios = pane.locator(s.RADIO)
        missing: list[str] = []
        aspect_trigger = pane.locator(s.ASPECT_MENU_BUTTON).first
        if await aspect_trigger.count():
            await aspect_trigger.click()
            menu_items = page.locator(
                f"{s.ASPECT_MENU_PANEL} {s.MENU_ITEM_RADIO}, {s.OVERLAY} {s.MENU_ITEM_RADIO}"
            )
            await menu_items.first.wait_for(state="visible", timeout=5000)
            for aspect in Aspect:
                pat = re.compile(rf"^\s*{re.escape(aspect.value)}(?!\d|:)")
                if not await menu_items.filter(has_text=pat).count():
                    missing.append(aspect.value)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(150)
        else:
            for aspect in Aspect:
                if not await radios.filter(
                    has=page.locator(f"mat-icon:text-is('{aspect.icon}')")
                ).count():
                    missing.append(aspect.value)
        for n in COUNTS:
            if not await radios.filter(has_text=count_pattern(n)).count():
                missing.append(f"x{n}")
        await close_popups()
        if missing:
            raise FlowError(f"image options missing: {', '.join(missing)}")
        return f"{len(Aspect)} aspects, 1-{max(COUNTS)} images"

    async def models(
        mode_icon: str, required: Sequence[str], optional: Sequence[str] = ()
    ) -> str | tuple[str, str]:
        offered = await offered_models(mode_icon)
        missing_req = missing_labels(list(offered), required)
        if missing_req:
            raise FlowError(f"active models missing: {', '.join(missing_req)}")
        missing_opt = missing_labels(list(offered), list(optional))
        notes = [
            f"{name}: {note}"
            for name, note in offered.items()
            if note and any(name.endswith(w) for w in [*required, *optional])
        ]
        problems = [f"retired/not offered: {', '.join(missing_opt)}"] if missing_opt else []
        if notes:
            problems.append("Flow notes " + "; ".join(notes))
        if problems:
            return WARN, ". ".join(problems)
        return f"all {len(required)} active models offered"

    async def video_options() -> str | tuple[str, str]:
        # Sets the default clip options (Omni 1.2, 16:9, 720p, 8 s slider, x1) and reads price.
        price = await flow.apply_video_options(VideoOptions())
        if price is None:
            return WARN, "options set, but the credit price could not be read"
        return f"Omni 1.2 options, slider and price ({price} credits for 8 s at 720p)"

    async def animate_mode() -> str | tuple[str, str]:
        await flow._ensure_direct_mode(s.MODE_ANIMATE)
        slots = await page.locator(s.EMPTY_SLOT).count()
        if slots < 2:
            raise FlowError(f"/animate shows {slots} frame slots; expected 2")
        price = await flow.apply_video_options(VideoOptions(), has_frames=True)
        if price is None:
            return WARN, "/animate frame slots present, but credit price could not be read"
        return f"/animate start/end slots and price ({price} credits)"

    async def grid() -> str | tuple[str, str]:
        await page.evaluate(SCROLL_TOP_JS, s.GRID_SCROLLER)
        await page.wait_for_timeout(400)
        tiles = await page.evaluate(GRID_TILES_JS)
        image = next((tile for tile in tiles if tile[1] == "image"), None)
        if image is None:
            return WARN, "no image in the project; the tile menu was not checked"
        img = await flow._media_img(image[0])
        await img.hover()
        await img.locator(f"xpath=ancestor::{s.IMAGE_TILE}[1]").locator(s.TILE_MENU).first.click()
        await need(s.MENU_ADD_TO_PROMPT, "the tile menu's 'add to prompt'")
        missing = [
            what
            for what, selector in (("animate", s.MENU_ANIMATE), ("download", s.MENU_DOWNLOAD))
            if not await page.locator(selector).count()
        ]
        await close_popups()
        if missing:
            raise FlowError(f"the tile menu has no {' or '.join(missing)} entry")
        return f"{len(tiles)} tiles shown; tile menu has add to prompt, animate, download"

    async def upload_menu() -> str:
        await page.locator(s.PICKER_OPEN).first.click()
        await need(s.MENU_UPLOAD, "the add menu's upload entry")
        await close_popups()
        return "the prompt add menu offers upload"

    media_id: str | None = None

    async def media_list() -> str | tuple[str, str]:
        nonlocal media_id
        items = await flow.list_media()
        media_id = next((i.media_id for i in items if i.kind == "image"), None)
        if not items:
            return WARN, "the project lists no media"
        if items[0].created is None:
            return WARN, "Flow's media list reply was not readable; read from the grid instead"
        return f"{len(items)} media read from Flow's own list"

    async def edit_view() -> str | tuple[str, str]:
        if media_id is None:
            return WARN, "no image in the project; the edit view was not checked"
        try:
            urls = await flow.edit_view_urls(media_id)
            await need(s.EDIT_DOWNLOAD, "the edit view's download button", 15)
            await need(s.EDIT_TITLE, "the edit view's title field")
        finally:
            await flow.reload()
        if "image" not in urls:
            raise FlowError("the edit view carried no downloadable image URL")
        return "download button, title field and a downloadable URL"

    async def step(name: str, probe: Probe) -> None:
        if not await doctor.run(name, probe):
            await close_popups()  # a failed check can leave a menu or pane open

    active_image = [
        ImageModel.NANO_BANANA_3.label,
        ImageModel.NANO_BANANA_2_1.label,
        ImageModel.NANO_BANANA_2_LITE.label,
    ]
    active_video = [VideoModel.OMNI_FLASH_1_2.label, VideoModel.VEO_LITE.label]
    retired_video = [
        VideoModel.OMNI_FLASH.label,
        VideoModel.VEO_FAST.label,
        VideoModel.VEO_QUALITY.label,
    ]

    await flow.reset()
    await step("image options", image_options)  # also leaves the prompt box in /image
    await step("prompt box", prompt_box)
    await step(
        "image models",
        lambda: models(s.MODE_IMAGE, active_image, [ImageModel.NANO_BANANA_PRO.label]),
    )
    await step("video options and price", video_options)
    await step("animate mode and slots", animate_mode)
    await step("video models", lambda: models(s.MODE_VIDEO, active_video, retired_video))
    await flow.reset()
    await step("grid and tile menu", grid)
    await step("upload menu", upload_menu)
    await step("media list", media_list)
    await step("edit view", edit_view)
