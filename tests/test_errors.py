"""Errors tell a script whether credits were spent and what to do next."""

from __future__ import annotations

import json
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock

import pytest
from click.testing import CliRunner

from studiowright import __version__, chrome, cli, errors, mcp_server, paths
from studiowright.flow import batchexecute as be
from studiowright.flow import page as flow_page
from studiowright.flow.options import OptionError, VideoOptions
from studiowright.flow.page import FlowPage, VideoClip
from studiowright.studio import Studio, VideoRequest

PROJECT = "00000000-0000-4000-8000-000000000001"
FIRST = "00000000-0000-4000-8000-000000000002"
SECOND = "00000000-0000-4000-8000-000000000003"
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 60


@pytest.mark.parametrize(
    ("reason", "kind", "step"),
    [
        ("PUBLIC_ERROR_UNUSUAL_ACTIVITY", errors.UnusualActivity, "wait"),
        ("PUBLIC_ERROR_PER_MODEL_DAILY_QUOTA_REACHED", errors.QuotaReached, "other_model"),
        ("PUBLIC_ERROR_UNSAFE_GENERATION", errors.GenerationRefused, "fix_input"),
    ],
)
def test_flows_refusals_are_told_apart(reason: str, kind: type, step: str) -> None:
    with pytest.raises(kind) as caught:
        flow_page._raise_for_refusal(be.RpcError("ogiZ0b", 3, [reason]))
    details = errors.describe(caught.value)
    assert (details["charged"], details["next_step"]) == ("no", step)


def test_describe_names_the_job_and_the_wait() -> None:
    exc = errors.CoolingDown(time.time() + 600)
    assert 595 <= errors.describe(exc)["retry_after_s"] <= 600
    late = errors.NotReady("late")
    late.job_id, late.media_ids = "abc", [FIRST]
    details = errors.describe(late)
    assert (details["charged"], details["next_step"], details["exit_code"]) == (
        "maybe",
        "recover",
        14,
    )
    assert (details["job_id"], details["media_ids"]) == ("abc", [FIRST])
    assert errors.describe(OptionError("bad"))["charged"] == "no"
    assert errors.describe(KeyError("x"))["charged"] == "maybe"


def test_the_cli_prints_errors_as_json_and_exits_with_their_code(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path))

    class Refusing:
        def __init__(self, _profile: str) -> None: ...

        async def __aenter__(self) -> Any:
            raise errors.UnusualActivity("Flow said no")

        async def __aexit__(self, *_: object) -> None: ...

    monkeypatch.setattr(cli, "Studio", Refusing)
    result = CliRunner().invoke(cli.main, ["image", "x", "--json"])
    assert result.exit_code == 10
    answer = json.loads(result.stdout)
    assert (answer["ok"], answer["charged"], answer["next_step"]) == (False, "no", "wait")
    assert "credits spent: no" in result.stderr


@pytest.fixture
def studio(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Studio:
    monkeypatch.setenv(paths.HOME_ENV, str(tmp_path))
    studio = Studio("test")
    studio._session = SimpleNamespace(  # type: ignore[assignment]
        find_page=lambda _: None, close_chrome=AsyncMock()
    )
    monkeypatch.setattr(studio, "_project", AsyncMock(return_value=PROJECT))
    monkeypatch.setattr(studio.governor, "wait_turn", AsyncMock())
    return studio


def fake_flow(monkeypatch: pytest.MonkeyPatch, **parts: Any) -> Any:
    flow = SimpleNamespace(
        project_id=PROJECT,
        freshen=AsyncMock(),
        reset=AsyncMock(),
        check_attached=AsyncMock(),
        apply_video_options=AsyncMock(return_value=24),
        submitted=False,
        credits_left=None,
    )
    for name, part in parts.items():
        setattr(flow, name, part)
    monkeypatch.setattr(FlowPage, "open", AsyncMock(return_value=flow))
    return flow


@pytest.mark.parametrize("price", [None, 25])
async def test_a_limit_refuses_a_dearer_or_unreadable_price(
    studio: Studio, monkeypatch: pytest.MonkeyPatch, price: int | None
) -> None:
    flow = fake_flow(monkeypatch, apply_video_options=AsyncMock(return_value=price))
    flow.generate_video = AsyncMock()
    with pytest.raises(errors.OverBudget, match="nothing was submitted") as caught:
        await studio.video(VideoRequest("x", VideoOptions(), max_credits=24))
    flow.generate_video.assert_not_called()
    assert errors.describe(caught.value)["charged"] == "no"


async def test_a_refusal_rests_chrome_and_says_how_long_to_wait(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse = AsyncMock(side_effect=errors.UnusualActivity("unusual"))
    fake_flow(monkeypatch, generate_video=refuse, submitted=True)
    with pytest.raises(errors.UnusualActivity) as caught:
        await studio.video(VideoRequest("x"))
    details = errors.describe(caught.value)
    assert details["charged"] == "no" and 2600 < details["retry_after_s"] <= 2700
    studio._session.close_chrome.assert_awaited_once()  # type: ignore[union-attr]


async def test_chrome_stays_open_while_music_or_downloads_use_it(studio: Studio) -> None:
    other = Studio("test")
    with other._download_lock:
        await studio._rest_chrome()
    studio._session.close_chrome.assert_not_called()  # type: ignore[union-attr]


async def test_one_lost_file_does_not_fail_a_paid_job(
    studio: Studio, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    async def download(url: str, target: Path, _size: int | None) -> Path:
        if url == "lost":
            raise errors.NotDelivered("the download failed: HTTP 500")
        target = target.with_suffix(".mp4")
        target.write_bytes(b"clip")
        return target

    clips = [VideoClip(FIRST, "lost"), VideoClip(SECOND, "fine")]
    flow = fake_flow(monkeypatch, generate_video=AsyncMock(return_value=clips))
    flow.download, flow.submitted = download, True
    request = VideoRequest("x", VideoOptions(count=2), out_dir=tmp_path)
    result = await studio.video(request)
    assert len(result["files"]) == 1 and FIRST in result["notes"][0]

    flow.generate_video = AsyncMock(return_value=clips[:1])
    with pytest.raises(errors.NotDelivered) as caught:
        await studio.video(request)
    details = errors.describe(caught.value)
    assert (details["charged"], details["next_step"]) == ("yes", "recover")
    assert details["media_ids"] == [FIRST]

    # What was paid for is fetched, not made again.
    studio.download = AsyncMock(  # type: ignore[method-assign]
        return_value={"files": ["clip.mp4"], "errors": {}}
    )
    recovered = await studio.recover(details["job_id"])
    assert recovered["files"] == ["clip.mp4"]
    assert studio.store.job(details["job_id"])["status"] == "done"


async def test_nothing_to_recover_from_a_job_flow_never_took(studio: Studio) -> None:
    job_id = studio.store.create_job("video", "test", PROJECT, {})
    with pytest.raises(ValueError, match="made nothing and cost nothing"):
        await studio.recover(job_id)
    with pytest.raises(ValueError, match="has no job"):
        await studio.recover("nope")


async def test_no_download_keeps_the_media_in_flow(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    flow = fake_flow(monkeypatch, generate_video=AsyncMock(return_value=[VideoClip(FIRST, "fine")]))
    flow.download = AsyncMock()
    result = await studio.video(VideoRequest("x", download=False))
    assert (result["files"], result["media_ids"], result["stage"]) == ([], [FIRST], "generated")
    flow.download.assert_not_called()


HOUR = 3600.0


@pytest.mark.parametrize(
    ("loaded", "submit", "refusal", "stale"),
    [
        (0, 0, 0, True),  # open for hours, idle since
        (0, 4 * HOUR - 60, 0, False),  # open for hours, but busy
        (4 * HOUR - 300, 0, 0, False),  # just loaded
        (4 * HOUR - 300, 4 * HOUR - 200, 4 * HOUR - 100, True),  # refused since it was loaded
        (4 * HOUR - 60, 0, 4 * HOUR - 100, False),  # loaded after the refusal
    ],
)
def test_only_pages_left_open_or_refused_are_loaded_again(
    loaded: float, submit: float, refusal: float, stale: bool
) -> None:
    assert flow_page.is_stale(loaded, 4 * HOUR, submit, refusal) is stale


def answers(*replies: tuple[int, bytes]) -> FlowPage:
    queue = [
        SimpleNamespace(status=status, body=AsyncMock(return_value=body))
        for status, body in replies
    ]
    request = SimpleNamespace(get=AsyncMock(side_effect=queue))
    return FlowPage(SimpleNamespace(context=SimpleNamespace(request=request)), PROJECT)  # type: ignore[arg-type]


async def test_downloads_are_checked_and_tried_once_more(tmp_path: Path) -> None:
    flow = answers((200, JPEG[:20]), (200, JPEG))
    saved = await flow.download("u", tmp_path / "a.bin", len(JPEG))
    assert saved == tmp_path / "a.jpg" and saved.read_bytes() == JPEG
    for bad in ((200, b"<html>sign in</html>"), (200, b""), (403, JPEG), (200, JPEG[:20])):
        with pytest.raises(errors.NotDelivered):
            await answers(bad, bad).download("u", tmp_path / "b.bin", len(JPEG))
    assert [p.name for p in tmp_path.iterdir()] == ["a.jpg"]


async def test_nothing_is_submitted_with_a_reference_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    flow = FlowPage(SimpleNamespace(), PROJECT)  # type: ignore[arg-type]
    monkeypatch.setattr(flow, "attachments", AsyncMock(return_value=1))
    await flow.check_attached(1)
    with pytest.raises(errors.PageChanged, match="1 of 2 references; nothing was submitted"):
        await flow.check_attached(2)


@pytest.mark.parametrize(("age", "wait"), [(2, 10), (12, None), (500, None)])
async def test_a_page_that_just_loaded_settles_before_a_submit(
    monkeypatch: pytest.MonkeyPatch, age: float, wait: float | None
) -> None:
    page = SimpleNamespace(wait_for_load_state=AsyncMock())
    flow = FlowPage(page, PROJECT)  # type: ignore[arg-type]
    monkeypatch.setattr(flow, "loaded_at", AsyncMock(return_value=1000.0))
    monkeypatch.setattr(flow_page, "time", SimpleNamespace(time=lambda: 1000.0 + age))
    nap = AsyncMock()
    monkeypatch.setattr(flow_page.asyncio, "sleep", nap)
    await flow._settle()
    assert [call.args[0] for call in nap.await_args_list] == ([wait] if wait else [])


# Playwright's pipes are closed by the garbage collector on Windows, which warns.
@pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning")
def test_before_the_first_sign_in_nothing_can_have_been_charged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(paths, "home", lambda: tmp_path)
    monkeypatch.setattr(chrome, "endpoint_version", lambda port: None)
    result = CliRunner().invoke(cli.main, ["image", "a red kite", "--json"])
    assert result.exit_code == 3
    details = json.loads(result.stdout)
    assert (details["charged"], details["next_step"]) == ("no", "sign_in")
    assert "sw auth login" in details["message"]
    assert str(tmp_path) not in details["message"]
    assert "No profiles yet" in CliRunner().invoke(cli.main, ["credits", "--all"]).output


def test_the_server_tells_its_version() -> None:
    assert mcp_server.server.version == __version__
