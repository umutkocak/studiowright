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

from playwright.async_api import Locator, Page

from studiowright import paths
from studiowright.flow import selectors as s
from studiowright.flow.options import (
    COUNTS,
    LEAVING,
    RETIRED,
    Aspect,
    ImageModel,
    ImageOptions,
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

    direct = await flow.direct()

    async def image_pane() -> Locator:
        if direct:
            await flow._enter_command(s.MODE_IMAGE)
        pane = await flow._settings_pane()
        if not direct:
            await flow._radio(pane, icon=s.MODE_IMAGE)
        return pane

    async def video_pane() -> Locator:
        if direct:
            await flow._enter_command(s.MODE_VIDEO)
        pane = await flow._settings_pane()
        if not direct:
            await flow._radio(pane, icon=s.MODE_VIDEO)
        return pane

    async def prompt_box() -> str:
        if direct:
            await flow._enter_command(s.MODE_IMAGE)
        await need(s.COMPOSER, "the prompt text field")
        await need(s.SUBMIT, "the generate button")
        # The picker button is there in image mode; a video "frames" box has start/end slots.
        await page.locator(s.PICKER_OPEN).first.click(timeout=5000)
        await need(s.PICKER_SEARCH, "the media picker's search field")
        await need(s.PICKER_UPLOAD, "the media picker's upload button")
        await close_popups()
        layout = "direct layout (slash commands)" if direct else "classic layout"
        return f"{layout}: text field, generate button, media picker with search and upload"

    async def offered_models(open_pane: Callable[[], Awaitable[Locator]]) -> dict[str, str]:
        """Each entry's model name and its caption (e.g. when Flow retires the model)."""
        pane = await open_pane()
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
        pane = await image_pane()
        radios = pane.locator(s.RADIO)
        aspect_btn = pane.locator(s.ASPECT_MENU_BUTTON)
        if await aspect_btn.count():
            await aspect_btn.first.click()
            entries = page.locator(s.MENU_ITEM_RADIO)
            await entries.first.wait_for(state="visible", timeout=5000)
            offered_aspects = await entries.all_inner_texts()
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(150)
            missing = [
                aspect.value
                for aspect in Aspect
                if not any(
                    re.match(rf"^\s*{re.escape(aspect.value)}(?!\d)", text)
                    for text in offered_aspects
                )
            ]
        else:
            missing = [
                aspect.value
                for aspect in Aspect
                if aspect.icon
                and not await radios.filter(
                    has=page.locator(f"mat-icon:text-is('{aspect.icon}')")
                ).count()
            ]
        for n in COUNTS:
            if not await radios.filter(has_text=count_pattern(n)).count():
                missing.append(f"x{n}")
        await close_popups()
        if missing:
            raise FlowError(f"image options missing: {', '.join(missing)}")
        return f"{len(Aspect)} aspects, 1-{max(COUNTS)} images"

    async def nano_banana_3() -> str | tuple[str, str]:
        await flow.apply_image_options(ImageOptions.build(ImageModel.NANO_BANANA_3))
        pane = await image_pane()
        levels = await pane.locator(s.THINKING_RADIO).count()
        sizes = await pane.locator(s.RADIO).filter(has_text=re.compile(r"^\s*[12]k\s*$")).count()
        await close_popups()
        if levels != 3 or sizes != 2:
            return WARN, "this account offers no 1k/2k or no thinking level for Nano Banana 3"
        return "1k/2k and three thinking levels"

    async def models(
        open_pane: Callable[[], Awaitable[Locator]], known: Sequence[ImageModel | VideoModel]
    ) -> str | tuple[str, str]:
        offered = await offered_models(open_pane)
        missing = missing_labels(
            list(offered), [m.label for m in known if m not in RETIRED and m not in LEAVING]
        )
        problems = [f"not offered on this account: {', '.join(missing)}"] if missing else []
        back = [
            m.value for m in known if m in RETIRED and not missing_labels([*offered], [m.label])
        ]
        if back:
            problems.append(f"inactive in StudioWright but offered here: {', '.join(back)}")
        new = [
            name
            for name in offered
            if not any(re.search(re.escape(m.label) + r"\s*$", name) for m in known)
        ]
        if new:
            problems.append(f"new in Flow, unknown to StudioWright: {', '.join(new)}")
        notes = [f"{name}: {note}" for name, note in offered.items() if note]
        if notes:
            problems.append("Flow notes " + "; ".join(notes))
        if problems:
            return WARN, ". ".join(problems)
        return f"offered: {', '.join(offered)}"

    async def video_options() -> str | tuple[str, str]:
        # Sets the default clip options (Omni 1.2, 16:9, 720p, 8 s, x1) and reads the price.
        price = await flow.apply_video_options(VideoOptions())
        if price is None:
            return WARN, "options set, but the credit price could not be read"
        return f"aspect, resolution, length slider and the price ({price} credits for 8 s at 720p)"

    async def frames() -> str:
        price = await flow.apply_video_options(VideoOptions(), frames=True)
        slots = await page.locator(s.EMPTY_SLOT).count()
        if slots < 2:
            raise FlowError(f"the prompt box shows {slots} empty frame slots instead of 2")
        return f"start and end slots ({price} credits for the default clip)"

    async def balance() -> str | tuple[str, str]:
        credits = await flow.credits()
        if credits is None:
            return WARN, "Flow's credit balance was not readable"
        return f"{credits} credits"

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
        _record, urls = await flow.medium(media_id)
        try:
            await page.goto(f"{flow.url}/edit/{media_id}", wait_until="domcontentloaded")
            await need(s.EDIT_DOWNLOAD, "the edit view's download button", 15)
            await need(s.EDIT_TITLE, "the edit view's title field")
        finally:
            await flow.reload()
        if "image" not in urls:
            raise FlowError("Flow's record of the image carried no signed URL")
        return "download button, title field and a signed URL"

    async def step(name: str, probe: Probe) -> None:
        if not await doctor.run(name, probe):
            await close_popups()  # a failed check can leave a menu or pane open

    await flow.reset()
    await step("image options", image_options)  # also leaves the prompt box in image mode
    await step("prompt box", prompt_box)
    await step("Nano Banana 3 options", nano_banana_3)
    await step("image models", lambda: models(image_pane, list(ImageModel)))
    await step("video options and price", video_options)
    await step("video frames", frames)
    await step("video models", lambda: models(video_pane, list(VideoModel)))
    await flow.reset()
    await step("grid and tile menu", grid)
    await step("credit balance", balance)
    await step("media list", media_list)
    await step("edit view", edit_view)
