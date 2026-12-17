"""Every option Flow's composer offers, with the locale-proof handle that selects it.

Handles are icon ligatures or locale-neutral tokens (``16:9``, ``x2``, ``720p``) and model
names, which Flow does not translate. Measured on flow.google.com on 2026-10-10 and again
after Flow's December redesign on 2026-12-17.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any


class OptionError(ValueError):
    """A combination Flow does not offer."""


class ModelRetired(OptionError):
    """Flow has withdrawn the model; StudioWright keeps its driver but does not start it."""


@dataclass(frozen=True)
class Retirement:
    """When Flow withdraws a model and what to use instead."""

    on: str
    successor: str


class ImageModel(Enum):
    NANO_BANANA_3 = "nano-banana-3"
    NANO_BANANA_2_1 = "nano-banana-2.1"
    NANO_BANANA_PRO = "nano-banana-pro"
    NANO_BANANA_2_LITE = "nano-banana-2-lite"

    @property
    def label(self) -> str:
        return {
            ImageModel.NANO_BANANA_3: "Nano Banana 3",
            ImageModel.NANO_BANANA_2_1: "Nano Banana 2.1",
            ImageModel.NANO_BANANA_PRO: "Nano Banana Pro",
            ImageModel.NANO_BANANA_2_LITE: "Nano Banana 2 Lite",
        }[self]

    @property
    def default_resolution(self) -> str | None:
        """Flow's own preset; None when the model has no resolution choice."""
        return "2k" if self is ImageModel.NANO_BANANA_3 else None

    @property
    def default_thinking(self) -> str | None:
        """Flow's own preset; None when the model has no thinking level."""
        return {ImageModel.NANO_BANANA_3: "medium", ImageModel.NANO_BANANA_2_1: "high"}.get(self)


class VideoModel(Enum):
    OMNI_FLASH = "omni-flash"
    OMNI_FLASH_1_2 = "omni-flash-1.2"
    VEO_LITE = "veo-lite"
    VEO_FAST = "veo-fast"
    VEO_QUALITY = "veo-quality"

    @property
    def label(self) -> str:
        return {
            VideoModel.OMNI_FLASH: "Omni 1.1 Flash",
            VideoModel.OMNI_FLASH_1_2: "Omni 1.2 Flash",
            VideoModel.VEO_LITE: "Veo 3.1 - Lite",
            VideoModel.VEO_FAST: "Veo 3.1 - Fast",
            VideoModel.VEO_QUALITY: "Veo 3.1 - Quality",
        }[self]

    @property
    def has_length_and_resolution(self) -> bool:
        """Only Omni offers both a duration and a resolution."""
        return self in (VideoModel.OMNI_FLASH, VideoModel.OMNI_FLASH_1_2)

    @property
    def durations(self) -> tuple[int, ...]:
        """Clip lengths Flow offers: Omni 1.2 as a 3-15 s slider (measured 2026-11-07), Omni
        1.1 as 4/6/8/10 s radios, Veo Lite as 4/6/8 s radios on some accounts (Ultra,
        2026-12-17; elsewhere it always makes 8 s); the other Veo models none."""
        if self is VideoModel.OMNI_FLASH_1_2:
            return tuple(range(3, 16))
        if self is VideoModel.VEO_LITE:
            return VEO_DURATIONS
        return DURATIONS if self.has_length_and_resolution else ()


#: Models Flow has withdrawn (gone from every menu checked on 2026-12-17). Their options and
#: page steps stay in place, so one that comes back only has to leave this table; until then
#: they are refused before Chrome is touched. ``STUDIOWRIGHT_ALLOW_RETIRED=1`` tries anyway.
RETIRED: dict[ImageModel | VideoModel, Retirement] = {
    VideoModel.OMNI_FLASH: Retirement("on 7 December 2026", "omni-flash-1.2"),
    VideoModel.VEO_FAST: Retirement("on 7 December 2026", "omni-flash-1.2 or veo-lite"),
    VideoModel.VEO_QUALITY: Retirement("on 7 December 2026", "omni-flash-1.2 or veo-lite"),
}
#: Models on their way out: still offered to some accounts, already gone for others.
LEAVING: dict[ImageModel | VideoModel, Retirement] = {
    ImageModel.NANO_BANANA_PRO: Retirement("on 22 December 2026", "nano-banana-3"),
}
ALLOW_RETIRED_ENV = "STUDIOWRIGHT_ALLOW_RETIRED"


def check_retired(model: Any, gone: Retirement | None) -> None:
    """Refuse a withdrawn model by naming its successor."""
    if gone and os.environ.get(ALLOW_RETIRED_ENV, "").strip() not in ("1", "true", "yes"):
        raise ModelRetired(
            f"{model.value} ({model.label}) is inactive: Google withdrew it {gone.on}; "
            f"use {gone.successor}"
        )


def model_table() -> list[dict[str, Any]]:
    """Every model StudioWright knows: its state and what it takes."""
    rows = []
    for model in (*ImageModel, *VideoModel):
        gone, leaving = RETIRED.get(model), LEAVING.get(model)
        fate = gone or leaving
        takes: list[str] = []
        if isinstance(model, ImageModel):
            takes += ["1k/2k"] if model.default_resolution else []
            takes += ["thinking low/medium/high"] if model.default_thinking else []
        else:
            takes += (
                [f"{RESOLUTIONS[0]}/{RESOLUTIONS[1]}"] if model.has_length_and_resolution else []
            )
            lengths = model.durations
            if len(lengths) > 4:
                takes.append(f"{lengths[0]}-{lengths[-1]} s")
            elif lengths:
                takes.append("/".join(map(str, lengths)) + " s")
        rows.append(
            {
                "kind": "image" if isinstance(model, ImageModel) else "video",
                "model": model.value,
                "state": "inactive" if gone else "leaving" if leaving else "active",
                "takes": takes,
                "note": f"  withdrawn {fate.on}; use {fate.successor}" if fate else "",
            }
        )
    return rows


class Aspect(Enum):
    BANNER_8_1 = "8:1"
    PANORAMA_4_1 = "4:1"
    CINEMA = "21:9"
    LANDSCAPE = "16:9"
    LANDSCAPE_3_2 = "3:2"
    LANDSCAPE_4_3 = "4:3"
    LANDSCAPE_5_4 = "5:4"
    SQUARE = "1:1"
    PORTRAIT_4_5 = "4:5"
    PORTRAIT_3_4 = "3:4"
    PORTRAIT_2_3 = "2:3"
    PORTRAIT = "9:16"
    TOWER_1_4 = "1:4"
    TOWER_1_8 = "1:8"

    @property
    def icon(self) -> str | None:
        """The icon of the ratio's radio button; ratios that exist only in the image
        menu Flow added in December 2026 have none."""
        return {
            Aspect.LANDSCAPE: "crop_16_9",
            Aspect.LANDSCAPE_4_3: "crop_landscape",
            Aspect.SQUARE: "crop_square",
            Aspect.PORTRAIT_3_4: "crop_portrait",
            Aspect.PORTRAIT: "crop_9_16",
        }.get(self)


VIDEO_ASPECTS = (Aspect.LANDSCAPE, Aspect.PORTRAIT)


class VideoMode(Enum):
    FRAMES = "frames"
    INGREDIENTS = "ingredients"

    @property
    def icon(self) -> str:
        return {VideoMode.FRAMES: "crop_free", VideoMode.INGREDIENTS: "chrome_extension"}[self]


RESOLUTIONS = ("360p", "720p")
IMAGE_RESOLUTIONS = ("1k", "2k")
#: In the order of Flow's buttons, whose texts are translated.
THINKING_LEVELS = ("low", "medium", "high")
DURATIONS = (4, 6, 8, 10)
VEO_DURATIONS = (4, 6, 8)
DEFAULT_DURATION = 8
COUNTS = (1, 2, 3, 4)


def _parse_enum[E: Enum](kind: type[E], value: E | str) -> E:
    if isinstance(value, kind):
        return value
    text = str(value).strip().lower()
    for member in kind:
        if text in (str(member.value).lower(), member.name.lower()):
            return member
    choices = ", ".join(str(m.value) for m in kind)
    raise OptionError(f"unknown {kind.__name__} {value!r}; choose one of: {choices}")


def _choice(
    kind: str, value: str | None, offered: tuple[str, ...], model: ImageModel
) -> str | None:
    """``value`` as Flow spells it; None keeps the model's preset."""
    if value is None:
        return None
    text = str(value).strip().lower()
    if text not in offered:
        raise OptionError(f"{kind} must be one of {offered}, got {value!r}")
    if getattr(model, f"default_{kind}") is None:
        takes = ", ".join(m.value for m in ImageModel if getattr(m, f"default_{kind}"))
        raise OptionError(f"{model.value} has no {kind} choice; {takes} does")
    return text


@dataclass(frozen=True)
class ImageOptions:
    model: ImageModel = ImageModel.NANO_BANANA_2_1
    aspect: Aspect = Aspect.LANDSCAPE
    count: int = 1
    #: ``1k`` or ``2k`` (Nano Banana 3); None means the model's preset.
    resolution: str | None = None
    #: ``low``, ``medium`` or ``high`` (Nano Banana 3 and 2.1); None means the model's preset.
    thinking: str | None = None

    @classmethod
    def build(
        cls,
        model: ImageModel | str = ImageModel.NANO_BANANA_2_1,
        aspect: Aspect | str = Aspect.LANDSCAPE,
        count: int = 1,
        resolution: str | None = None,
        thinking: str | None = None,
    ) -> ImageOptions:
        model_ = _parse_enum(ImageModel, model)
        check_retired(model_, RETIRED.get(model_))
        if count not in COUNTS:
            raise OptionError(f"count must be one of {COUNTS}, got {count}")
        return cls(
            model_,
            _parse_enum(Aspect, aspect),
            count,
            _choice("resolution", resolution, IMAGE_RESOLUTIONS, model_),
            _choice("thinking", thinking, THINKING_LEVELS, model_),
        )


@dataclass(frozen=True)
class VideoOptions:
    model: VideoModel = VideoModel.OMNI_FLASH_1_2
    mode: VideoMode = VideoMode.FRAMES
    aspect: Aspect = Aspect.LANDSCAPE
    resolution: str | None = "720p"
    duration: int | None = DEFAULT_DURATION
    count: int = 1

    @classmethod
    def build(
        cls,
        model: VideoModel | str = VideoModel.OMNI_FLASH_1_2,
        mode: VideoMode | str = VideoMode.FRAMES,
        aspect: Aspect | str = Aspect.LANDSCAPE,
        resolution: str | None = "720p",
        duration: int | None = DEFAULT_DURATION,
        count: int = 1,
    ) -> VideoOptions:
        model_ = _parse_enum(VideoModel, model)
        check_retired(model_, RETIRED.get(model_))
        aspect_ = _parse_enum(Aspect, aspect)
        if aspect_ not in VIDEO_ASPECTS:
            raise OptionError(f"video aspect must be 16:9 or 9:16, got {aspect_.value}")
        if count not in COUNTS:
            raise OptionError(f"count must be one of {COUNTS}, got {count}")
        if not model_.has_length_and_resolution:
            resolution = None
        elif resolution not in RESOLUTIONS:
            raise OptionError(f"resolution must be one of {RESOLUTIONS}, got {resolution}")
        offered = model_.durations
        if not offered:
            duration = None
        elif duration not in offered:
            raise OptionError(
                f"duration for {model_.value} must be {offered[0]}-{offered[-1]} s"
                if len(offered) > 4
                else f"duration for {model_.value} must be one of {offered} s",
            )
        return cls(model_, _parse_enum(VideoMode, mode), aspect_, resolution, duration, count)


def duration_pattern(seconds: int) -> re.Pattern[str]:
    """Matches a duration radio in any locale ("8s", "8 sn.", "8 Sek.")."""
    return re.compile(rf"^\s*{seconds}(?!\d)")


def count_pattern(count: int) -> re.Pattern[str]:
    return re.compile(rf"^\s*x{count}\s*$")
