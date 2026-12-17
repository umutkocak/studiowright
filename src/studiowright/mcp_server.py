"""StudioWright as an MCP server (stdio): the same operations as the CLI, for AI agents."""

from __future__ import annotations

import functools
import json
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from studiowright import __version__, paths
from studiowright.errors import FlowError, describe
from studiowright.flow.options import (
    COUNTS,
    IMAGE_RESOLUTIONS,
    LEAVING,
    RESOLUTIONS,
    RETIRED,
    THINKING_LEVELS,
    VIDEO_ASPECTS,
    Aspect,
    ImageModel,
    ImageOptions,
    VideoMode,
    VideoModel,
    VideoOptions,
)
from studiowright.music.options import (
    AudioFormat,
    ChatRequest,
    EditRequest,
    MusicRequest,
    VideoTemplate,
)
from studiowright.pacing import Governor, PaceSettings, save_pace
from studiowright.store import Store, job_record
from studiowright.studio import ImageRequest, Studio, VideoRequest

log = logging.getLogger("studiowright.mcp")

INSTRUCTIONS = """\
StudioWright drives Google Flow (images and video) and Google Flow Music (songs and
instrumentals) in the user's own signed-in Chrome, through their web UIs, using the user's
own subscriptions and credits.

- Images (Nano Banana) cost no credits; videos cost credits (the tool reports what Flow
  charges in Flow's own settings pane, not here). Ask before generating many videos.
- Each call takes real time: about 20-30 s for an image, 30-90 s for a clip.
- Calls are queued and paced per profile so Flow is not flooded. If Flow reports unusual
  activity the profile cools down (45 min, longer if it happens again); do not retry
  before that.
- References and frames accept a local file path (uploaded once, then reused by content)
  or a Flow media id returned by an earlier call.
- Every result lists the saved file paths and the media ids, which later calls can reuse.
  flow_list_media lists what a project holds; flow_download fetches any of it by id.
- Flow Music (music_* tools) has its own credit balance: about 5 credits per new song,
  extension, cover, replacement or variation; about 40 s each. music_library is free and
  shows the balance. Songs are referred to by the "id" values results return, or "last".
- A failed call says whether credits were spent ("charged": no / maybe / yes) and what to do
  ("next_step"): retry, wait (retry_after_s), recover (flow_recover with the job_id: fetches
  what was made without paying again), fix_input, other_model, sign_in, report.
- Uploading audio or images to Flow Music needs the user's own confirmation that they
  have the rights to the files (confirm_rights); never set it on your own.
"""

server = MCPServer("studiowright", instructions=INSTRUCTIONS, version=__version__)

#: Tools that can spend credits; ``sw mcp --no-spend`` leaves them out altogether.
SPENDING = ("flow_generate_video", "music_generate", "music_edit", "music_chat")


def tool[**P, R](operation: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    """Register a tool whose failures reach the caller with their reason. The MCP library
    hides any other exception behind "Error executing tool …", which would leave an agent
    guessing at a refusal, a cooldown or a withdrawn model."""

    @functools.wraps(operation)
    async def run(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return await operation(*args, **kwargs)
        except ToolError:
            raise
        except Exception as exc:
            details = describe(exc)
            if not isinstance(exc, FlowError | ValueError | FileNotFoundError):
                log.exception("%s failed", operation.__name__)
                details["message"] = f"{details['error']}: {details['message']}"
            facts = {k: v for k, v in details.items() if k not in ("message", "exit_code")}
            text = f"{details['message']}\n{json.dumps(facts, ensure_ascii=False)}"
            raise ToolError(text) from exc

    server.tool()(run)
    return run


def _profile(profile: str | None) -> str:
    return profile or os.environ.get("STUDIOWRIGHT_PROFILE") or paths.DEFAULT_PROFILE


def _out(out_dir: str | None) -> Path | None:
    return Path(out_dir).expanduser() if out_dir else None


@tool
async def flow_options() -> dict[str, Any]:
    """List every model and option Flow offers, with the defaults.

    "inactive" models are ones Flow has withdrawn: StudioWright refuses them and names the
    successor. "leaving" models still work on some accounts until the date given.
    """

    def fates(table: dict[Any, Any], kind: type) -> dict[str, str]:
        return {
            m.value: f"withdrawn {gone.on}; use {gone.successor}"
            for m, gone in table.items()
            if isinstance(m, kind)
        }

    return {
        "image": {
            "models": [m.value for m in ImageModel if m not in RETIRED],
            "default_model": ImageModel.NANO_BANANA_2_1.value,
            "leaving": fates(LEAVING, ImageModel),
            "aspects": [a.value for a in Aspect],
            "counts": list(COUNTS),
            "resolutions": {
                m.value: {"choices": list(IMAGE_RESOLUTIONS), "default": m.default_resolution}
                for m in ImageModel
                if m.default_resolution
            },
            "thinking": {
                m.value: {"choices": list(THINKING_LEVELS), "default": m.default_thinking}
                for m in ImageModel
                if m.default_thinking
            },
        },
        "video": {
            "models": [m.value for m in VideoModel if m not in RETIRED],
            "default_model": VideoOptions().model.value,
            "inactive": fates(RETIRED, VideoModel),
            "modes": {
                "frames": "optional start/end frames; text-only when none",
                "ingredients": "up to several reference images",
            },
            "aspects": [a.value for a in VIDEO_ASPECTS],
            "resolutions (omni only)": list(RESOLUTIONS),
            "durations_s": {
                m.value: list(m.durations) for m in VideoModel if m.durations and m not in RETIRED
            },
            "counts": list(COUNTS),
        },
    }


@tool
async def flow_generate_image(
    prompt: str,
    model: str = ImageModel.NANO_BANANA_2_1.value,
    aspect: str = "16:9",
    count: int = 1,
    refs: list[str] | None = None,
    project: str | None = None,
    out_dir: str | None = None,
    size: str | None = None,
    resolution: str | None = None,
    thinking: str | None = None,
    download: bool = True,
    profile: str | None = None,
) -> dict[str, Any]:
    """Generate 1-4 images in Google Flow and save them locally.

    model: "nano-banana-2.1" (default), "nano-banana-3" (most precise, native 2K),
    "nano-banana-2-lite" or "nano-banana-pro" (leaves Flow on 22 December 2026).
    aspect: 8:1, 4:1, 21:9, 16:9, 3:2, 4:3, 5:4, 1:1, 4:5, 3:4, 2:3, 9:16, 1:4 or 1:8.
    refs: reference images, each a local file path or a Flow media id.
    resolution: "1k" or "2k", what Nano Banana 3 generates (default 2k).
    thinking: "low", "medium" or "high" for Nano Banana 3 (default medium) and 2.1 (high).
    size: download size as Flow labels it, upscaled when larger than what was generated
    ("2K", "4K", "8K"); default original.
    download: false leaves the images in Flow (saves disk space); flow_download gets them.
    Returns file paths, media ids, image sizes and the job id.
    """
    request = ImageRequest(
        prompt,
        ImageOptions.build(model, aspect, count, resolution, thinking),
        tuple(refs or ()),
        project,
        _out(out_dir),
        size,
        download,
    )
    async with Studio(_profile(profile)) as studio:
        return await studio.image(request)


@tool
async def flow_generate_video(
    prompt: str,
    model: str = VideoOptions().model.value,
    mode: str = VideoMode.FRAMES.value,
    start: str | None = None,
    end: str | None = None,
    refs: list[str] | None = None,
    aspect: str = "16:9",
    resolution: str = "720p",
    duration: int = 8,
    count: int = 1,
    project: str | None = None,
    out_dir: str | None = None,
    size: str | None = None,
    max_credits: int | None = None,
    dry_run: bool = False,
    download: bool = True,
    profile: str | None = None,
) -> dict[str, Any]:
    """Generate a video clip in Google Flow (costs credits) and save it locally.

    mode "frames": optional start and end frame (file path or media id); text-to-video
    when neither is given. mode "ingredients": refs are reference images.
    model: "omni-flash-1.2" (default) or "veo-lite". omni-flash (Omni 1.1), veo-fast and
    veo-quality are inactive: Flow withdrew them in December 2026.
    duration: omni-flash-1.2 takes any whole number of seconds from 3 to 15; veo-lite 4, 6 or
    8 (some accounts only offer 8). resolution (360p/720p) applies to Omni only.
    size: download size as Flow labels it (e.g. "1080p" upscaled from a 720p clip, "270p"
    GIF); default original.
    max_credits: refuse before submitting if Flow's stated price is higher or unreadable.
    download: false leaves the clip in Flow; flow_download gets it later.
    dry_run: return Flow's price without submitting (free); frames and refs are not
    uploaded for it, since they do not change the price.
    Returns file paths, media ids and the credits Flow stated.
    """
    if end and not start:
        raise ValueError("an end frame needs a start frame")
    if mode == VideoMode.FRAMES.value and refs:
        raise ValueError("refs need mode 'ingredients'")
    if mode == VideoMode.INGREDIENTS.value and (start or end):
        raise ValueError("start/end frames need mode 'frames'")
    options = VideoOptions.build(model, mode, aspect, resolution, duration, count)
    request = VideoRequest(
        prompt,
        options,
        start,
        end,
        tuple(refs or ()),
        project,
        _out(out_dir),
        size,
        max_credits,
        dry_run,
        download,
    )
    async with Studio(_profile(profile)) as studio:
        return await studio.video(request)


@tool
async def music_generate(
    sound: str,
    lyrics: str | None = None,
    bpm: int | None = None,
    length: str | None = None,
    seed: int | None = None,
    model: str = MusicRequest.model.value,
    title: str | None = None,
    cover_image: str | None = None,
    cover_prompt: str | None = None,
    audio_format: str = "wav",
    out_dir: str | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Make a song or instrumental in Google Flow Music (flowmusic.app) and save the audio.

    sound: style, instruments, mood (e.g. "calm documentary underscore, soft piano").
    lyrics: song lyrics (any language); leave empty for an instrumental.
    length: "0:15"-"5:00" or seconds, in steps of 5 s. model: "lyria-4" (default) or
    "lyria-3.5" ("lyria-3-pro" is inactive: Flow Music no longer offers it).
    cover_image (a local file) or cover_prompt sets the song's cover art.
    audio_format: "wav" (48 kHz), "m4a" or "mp3". About 5 Flow Music credits per song.
    Returns the saved files and each song's id (for music_edit, music_stems, ...).
    """
    request = MusicRequest.build(
        sound,
        lyrics=lyrics,
        bpm=bpm,
        length=length,
        seed=seed,
        model=model,
        title=title,
        audio_format=audio_format,
        out_dir=_out(out_dir),
        cover_image=cover_image,
        cover_prompt=cover_prompt,
    )
    async with Studio(_profile(profile)) as studio:
        return await studio.music(request)


@tool
async def music_edit(
    song: str,
    mode: str,
    prompt: str | None = None,
    lyrics: str | None = None,
    start: str | None = None,
    end: str | None = None,
    seed: int | None = None,
    title: str | None = None,
    cover_image: str | None = None,
    cover_prompt: str | None = None,
    audio_format: str = "wav",
    out_dir: str | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Make a new song from an existing one in Google Flow Music.

    song: a song id from an earlier call, a unique id prefix, a flowmusic.app song URL, or
    "last" for the newest song. Uploaded audio (music_upload) works too.
    mode:
    - "extend": continue the song; start = where the extension begins, end = where the
      new song ends (both optional); prompt/lyrics describe the extension.
    - "cover": the whole song in another style; prompt is required (e.g. "slow jazz").
    - "replace": regenerate the part between start and end; prompt and/or lyrics.
    - "variation": new takes with the same prompt and lyrics (other fields ignored).
    - "trim": cut the song to start-end (no generation).
    Times look like "0:45" or "45". Lyrics replace the song's whole lyrics sheet.
    Extend, cover, replace and variation cost about as much as a new song.
    """
    fmt = AudioFormat(audio_format)
    async with Studio(_profile(profile)) as studio:
        if mode == "variation":
            return await studio.music_variation(song, fmt, _out(out_dir))
        if mode == "trim":
            return await studio.music_trim(song, start or "", end or "", fmt, _out(out_dir))
        request = EditRequest.build(
            song,
            mode,
            prompt=prompt,
            lyrics=lyrics,
            start=start,
            end=end,
            seed=seed,
            title=title,
            audio_format=fmt,
            out_dir=_out(out_dir),
            cover_image=cover_image,
            cover_prompt=cover_prompt,
        )
        return await studio.music_edit(request)


@tool
async def music_stems(
    song: str, audio_format: str = "wav", out_dir: str | None = None, profile: str | None = None
) -> dict[str, Any]:
    """Split a Flow Music song into drums, bass, vocals and other, and save each stem."""
    async with Studio(_profile(profile)) as studio:
        return await studio.music_stems(song, AudioFormat(audio_format), _out(out_dir))


@tool
async def music_video(
    song: str, template: str = "simple", out_dir: str | None = None, profile: str | None = None
) -> dict[str, Any]:
    """Save a Flow Music song as a vertical 720x1280 MP4 that plays it over its cover art.

    template: "simple", "modern" or "player". (AI-made music videos are a Producer
    conversation: use music_chat.)
    """
    async with Studio(_profile(profile)) as studio:
        return await studio.music_video(song, VideoTemplate(template), _out(out_dir))


@tool
async def music_download(
    songs: list[str],
    audio_format: str = "wav",
    out_dir: str | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Save existing Flow Music songs (ids, id prefixes or "last") as wav, m4a or mp3."""
    async with Studio(_profile(profile)) as studio:
        return await studio.music_download(songs, AudioFormat(audio_format), _out(out_dir))


@tool
async def music_library(limit: int = 20, profile: str | None = None) -> dict[str, Any]:
    """The newest songs in the Flow Music account (ids, titles, lengths, kinds) and the
    credit balance and plan. Free."""
    async with Studio(_profile(profile)) as studio:
        return await studio.music_library(limit)


@tool
async def music_chat(
    message: str,
    session: str | None = None,
    audio: str | None = None,
    images: list[str] | None = None,
    confirm_rights: bool = False,
    audio_format: str = "wav",
    out_dir: str | None = None,
    timeout_s: int = 900,
    profile: str | None = None,
) -> dict[str, Any]:
    """Talk to Flow Music's Producer agent, which can do everything the app can: write or
    edit lyrics, plan a song, remix your music, make an AI music video, and more.

    session: continue an earlier conversation (the "session" value a previous call
    returned); omit to start a new one. audio/images: local files to attach; Flow Music
    asks the user to confirm they have the rights to them, so set confirm_rights only
    when the user has said so. Songs the Producer makes during the turn are saved.
    Returns the reply text, any lyrics it wrote, suggested next steps and saved files.
    Chatting is free; songs and videos it makes cost credits (videos can be expensive).
    """
    request = ChatRequest.build(
        message,
        session=session,
        audio=audio,
        images=tuple(images or ()),
        confirm_rights=confirm_rights,
        audio_format=audio_format,
        out_dir=_out(out_dir),
        timeout_s=timeout_s,
    )
    async with Studio(_profile(profile)) as studio:
        return await studio.music_chat(request)


@tool
async def music_upload(
    file: str, confirm_rights: bool = False, profile: str | None = None
) -> dict[str, Any]:
    """Upload your own audio (max 40 MB) to Flow Music as a private song; returns its id
    for music_edit / music_stems. Flow Music asks the user to confirm they have the rights
    to the file: set confirm_rights only when the user has said so."""
    async with Studio(_profile(profile)) as studio:
        return await studio.music_upload(file, confirm_rights=confirm_rights)


@tool
async def flow_upload(
    files: list[str], project: str | None = None, profile: str | None = None
) -> dict[str, Any]:
    """Upload local images to a Flow project once; returns their media ids."""
    async with Studio(_profile(profile)) as studio:
        return await studio.upload(files, project)


@tool
async def flow_download(
    media_ids: list[str],
    project: str | None = None,
    out_dir: str | None = None,
    size: str | None = None,
    profile: str | None = None,
) -> dict[str, Any]:
    """Download existing images or clips by media id (or unique id prefix), e.g. a clip
    that finished after a timeout, optionally at another size ("2K", "1080p"). Generates
    nothing new."""
    async with Studio(_profile(profile)) as studio:
        return await studio.download(media_ids, project, _out(out_dir), size)


@tool
async def flow_list_media(
    project: str | None = None, limit: int = 50, profile: str | None = None
) -> dict[str, Any]:
    """List a Flow project's media, newest first: media id, kind (image, video or upload),
    title and grid position. flow_download fetches any of them by id. Generates nothing."""
    async with Studio(_profile(profile)) as studio:
        return await studio.media(project, limit)


@tool
async def flow_doctor(
    project: str | None = None, music: bool = False, profile: str | None = None
) -> dict[str, Any]:
    """Check, spending nothing, that Flow's page still has every button, menu and reply
    StudioWright uses (Flow changes its UI without notice). Run it when calls start failing
    in a way that looks like a UI change; "ok" is false when a check failed."""
    async with Studio(_profile(profile)) as studio:
        return await studio.doctor(project, music)


@tool
async def flow_pace(
    gap_s: float | None = None,
    jitter_s: float | None = None,
    cooldown_s: float | None = None,
    reset: bool = False,
    profile: str | None = None,
) -> dict[str, Any]:
    """Show or save a profile's submit pacing; saved values persist for every later call.

    gap_s: seconds between two submits (default 20); jitter_s: random extra seconds;
    cooldown_s: pause after an unusual-activity refusal (default 2700, doubled by a refusal
    in a row). A wider gap did not lower refusals when measured, so leave it unless the user
    asks. Environment variables still override.
    """
    name = _profile(profile)
    store = Store()
    if reset:
        store.set_setting(f"pace.{name}", "{}")
    if reset or any(v is not None for v in (gap_s, jitter_s, cooldown_s)):
        save_pace(store, name, {"gap_s": gap_s, "jitter_s": jitter_s, "cooldown_s": cooldown_s})
    settings = PaceSettings.load(store, name)
    return {
        "profile": name,
        "gap_s": settings.gap_s,
        "jitter_s": settings.jitter_s,
        "cooldown_s": settings.cooldown_s,
        "state": Governor(store, name, settings).status(),
    }


@tool
async def flow_create_project(
    title: str | None = None, make_default: bool = True, profile: str | None = None
) -> dict[str, Any]:
    """Create a Flow project; by default later calls use it."""
    async with Studio(_profile(profile)) as studio:
        project_id = await studio.create_project(title)
        if make_default:
            studio.use_project(project_id)
    return {"project_id": project_id, "default": make_default}


@tool
async def flow_use_project(project_id: str, profile: str | None = None) -> dict[str, Any]:
    """Make an existing Flow project (id from its URL) the default."""
    Studio(_profile(profile)).use_project(project_id)
    return {"default_project": project_id}


@tool
async def flow_job(job_id: str, profile: str | None = None) -> dict[str, Any]:
    """One job's request, state, media ids and files, from the local record (no browser)."""
    row = Store().job(job_id)
    if row is None or row["profile"] != _profile(profile):
        raise ValueError(f"no job {job_id!r} for this profile; flow_status lists recent ones")
    return job_record(row)


@tool
async def flow_recover(
    job_id: str, out_dir: str | None = None, size: str | None = None, profile: str | None = None
) -> dict[str, Any]:
    """Fetch what a failed or interrupted image or video job made, without generating (or
    paying) again."""
    async with Studio(_profile(profile)) as studio:
        return await studio.recover(job_id, _out(out_dir), size)


@tool
async def flow_credits(profile: str | None = None) -> dict[str, Any]:
    """The account's Flow credit balance, read live (free)."""
    name = _profile(profile)
    async with Studio(name) as studio:
        return {"profile": name, "credits": await studio.credits()}


@tool
async def flow_status(profile: str | None = None, limit: int = 10) -> dict[str, Any]:
    """Default project, known projects, recent jobs and pacing/cooldown state."""
    name = _profile(profile)
    store = Store()
    jobs = [
        {
            "id": row["id"],
            "kind": row["kind"],
            "status": row["status"],
            "error": row["error"],
            "result": row["result"],
        }
        for row in store.recent_jobs(name, limit)
    ]
    return {
        "profile": name,
        "default_project": store.get_setting(f"project.default.{name}"),
        "projects": [{"id": r["id"], "title": r["title"]} for r in store.projects(name)],
        "jobs": jobs,
        "pacing": Governor(store, name).status(),
        # Read live by flow_credits and after every clip; this is the latest.
        "flow_credits_last_seen": json.loads(store.get_setting(f"flow.credits.{name}") or "null"),
    }


def run(*, no_spend: bool = False) -> None:
    if no_spend:
        for name in SPENDING:
            server.remove_tool(name)
    server.run("stdio")
