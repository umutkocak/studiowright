from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from click.testing import CliRunner

from studiowright import batch as b
from studiowright.cli import main
from studiowright.flow.options import OptionError
from studiowright.music.options import (
    AudioFormat,
    ChatRequest,
    EditMode,
    EditRequest,
    MusicJob,
    MusicModel,
    MusicRequest,
    format_length,
    format_time,
    parse_length,
    parse_time,
    song_id,
)
from studiowright.music.page import SONG_KINDS, Watch, stem_name
from studiowright.music.stream import ChatStream
from studiowright.music.wire import Clip, Turn, clips_in, sse_events, upload_state

SONG = "1e4f82e9-fe67-4e71-b538-5637f04adf1b"


@pytest.mark.parametrize(
    ("value", "seconds"),
    [("0:15", 15), ("0:30", 30), ("1:30", 90), ("90", 90), (120, 120), ("5:00", 300), (None, None)],
)
def test_parse_length(value: Any, seconds: int | None) -> None:
    assert parse_length(value) == seconds


@pytest.mark.parametrize("value", ["0:14", "5:01", "abc", 14, 301])
def test_parse_length_rejects_out_of_range(value: Any) -> None:
    with pytest.raises(OptionError):
        parse_length(value)


def test_format_length() -> None:
    assert format_length(90) == "1:30"
    assert format_length(60) == "1:00"


@pytest.mark.parametrize(
    ("value", "seconds"), [("0:45", 45.0), ("1:05.5", 65.5), ("65", 65.0), (12, 12.0)]
)
def test_parse_time(value: Any, seconds: float) -> None:
    assert parse_time(value) == seconds


def test_format_time_matches_the_panel() -> None:
    assert format_time(45) == "0:45"
    assert format_time(65.5) == "1:05.5"
    assert format_time(150) == "2:30"


def test_song_id_accepts_ids_urls_prefixes_and_last() -> None:
    assert song_id(f"https://www.flowmusic.app/song/{SONG}") == SONG
    assert song_id(SONG.upper()) == SONG
    assert song_id("1e4f82e9") == "1e4f82e9"
    assert song_id("last") == "last"
    with pytest.raises(OptionError):
        song_id("my song")


def test_request_defaults_to_instrumental_wav_lyria_4() -> None:
    request = MusicRequest.build("calm piano")
    assert request.instrumental
    assert (request.model, request.audio_format) == (MusicModel.LYRIA_4, AudioFormat.WAV)
    assert MusicModel.LYRIA_4.label == "Lyria 4"
    assert MusicRequest.build("pop", model="lyria-3.5").model is MusicModel.LYRIA_3_5
    assert not MusicRequest.build("pop", lyrics="la la").instrumental
    assert MusicRequest.build("pop", audio_format="mp3").audio_format is AudioFormat.MP3


def test_request_validation() -> None:
    with pytest.raises(OptionError, match="describe"):
        MusicRequest.build("  ")
    with pytest.raises(OptionError, match="bpm"):
        MusicRequest.build("rock", bpm=0)
    with pytest.raises(OptionError, match="AudioFormat"):
        MusicRequest.build("rock", audio_format="flac")
    with pytest.raises(OptionError, match="either"):
        MusicRequest.build("rock", cover_image=__file__, cover_prompt="a fox")


def test_edit_request_rules() -> None:
    extend = EditRequest.build(SONG, "extend", end="2:30")
    assert (extend.mode, extend.end_s, extend.prompt) == (EditMode.EXTEND, 150.0, None)
    with pytest.raises(OptionError, match="prompt"):
        EditRequest.build(SONG, "cover")
    with pytest.raises(OptionError, match="whole song"):
        EditRequest.build(SONG, "cover", prompt="jazz", start="0:10")
    with pytest.raises(OptionError, match="after"):
        EditRequest.build(SONG, "replace", prompt="x", start="0:40", end="0:20")


def test_chat_request_needs_rights_for_files(tmp_path: Path) -> None:
    audio = tmp_path / "mine.wav"
    audio.write_bytes(b"RIFF")
    with pytest.raises(OptionError, match="rights"):
        ChatRequest.build("remix this", audio=audio)
    request = ChatRequest.build("remix this", audio=audio, confirm_rights=True, session=SONG)
    assert request.audio == audio and request.session == SONG


def test_clips_reads_both_reply_shapes() -> None:
    record = {
        "id": SONG,
        "title": "Untitled - drums",
        "op_type": "audio__split_stems",
        "duration": {"status": "completed", "value": "61.46"},
        "wav_url": f"https://storage.googleapis.com/producer-app-public/clips/{SONG}.wav",
        "audio_url": f"https://storage.googleapis.com/producer-app-public/clips/{SONG}.m4a",
        "created_at": "2026-10-10T21:01:35.707561Z",
        "lyrics": {"status": "completed", "value": {"text": "[Instrumental]"}},
    }
    (by_map,) = clips_in({"clips": {SONG: record}})
    (by_list,) = clips_in({"clips": [record]})
    assert by_map == by_list
    assert by_map.complete and round(by_map.duration_s or 0) == 61
    assert by_map.lyrics == "[Instrumental]"
    assert by_map.summary()["kind"] == "split_stems"
    assert stem_name(by_map) == "drums"
    pending = clips_in({"clips": {SONG: {**record, "duration": {"status": "pending"}}}})
    assert not pending[0].complete


STREAM = "\r\n\r\n".join(
    [
        'id: 1-0\r\nevent: begin\r\ndata: {"data": {}}',
        'id: 2-0\r\nevent: conversation_id\r\ndata: {"id": "c4aa26fb"}',
        'id: 3-0\r\nevent: part\r\ndata: {"index": 1, "status": "final", "part": '
        '{"content": "Write lyrics", "part_kind": "user-prompt"}, "delta": ""}',
        'id: 4-0\r\nevent: part\r\ndata: {"index": 2, "status": "start", "part": '
        '{"content": "I", "part_kind": "text"}, "delta": ""}',
        'id: 5-0\r\nevent: part\r\ndata: {"index": 2, "status": "final", "part": '
        '{"content": "Here are your lines.", "part_kind": "text"}, "delta": ""}',
        'id: 6-0\r\nevent: part\r\ndata: {"index": 3, "status": "final", "part": '
        '{"tool_name": "lyrics__register", "args": {"lyrics": "Waves on the shore"}, '
        '"tool_call_id": "t1", "part_kind": "tool-call"}, "delta": ""}',
        "id: 7-0\r\nevent: complete\r\ndata: {}",
        'id: 8-0\r\nevent: suggestion\r\ndata: {"parts": [{"tool_name": '
        '"synthetic__suggest_actions", "args": {"action1": "Make it folk", "action2": '
        '"Add a chorus"}, "tool_call_id": "t2", "part_kind": "tool-call"}]}',
        "id: 9-0\r\nevent: final\r\ndata: {}",
    ]
)


def test_turn_reads_the_producer_stream() -> None:
    events = sse_events(STREAM)
    assert events[0] == ("begin", {"data": {}})
    turn = Turn()
    turn.merge(events)
    assert turn.finished and turn.conversation_id == "c4aa26fb"
    assert turn.texts == ["Here are your lines."]
    assert turn.lyrics == "Waves on the shore"
    assert turn.suggestions == ["Make it folk", "Add a chorus"]
    assert turn.summary()["tools"] == ["lyrics__register"]


def test_upload_state() -> None:
    assert upload_state({"status": "pending", "decision": None}) == ("pending", None)
    assert upload_state({"status": "complete", "decision": "reject", "reason": "match"}) == (
        "rejected",
        "match",
    )


async def test_batch_chains_music_jobs(tmp_path: Path) -> None:
    path = tmp_path / "jobs.jsonl"
    lines = [
        {"id": "bed", "kind": "music", "sound": "calm piano", "length": "1:30"},
        {"id": "longer", "kind": "music", "action": "extend", "song": "bed", "end": "2:30"},
        {"id": "parts", "kind": "music", "action": "stems", "song": "longer"},
    ]
    path.write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")
    seen: list[MusicJob] = []

    async def run_music(job: MusicJob) -> dict[str, Any]:
        seen.append(job)
        return {"files": [f"{job.action}.wav"], "songs": [{"id": f"{len(seen):08d}{SONG[8:]}"}]}

    async def never(request: Any) -> dict[str, Any]:
        raise AssertionError("not an image/video job")

    summary = await b.run_batch(path, never, never, run_music=run_music)
    assert summary.done == 3
    create, extend, stems = seen
    assert isinstance(create.request, MusicRequest) and create.request.length_s == 90
    assert isinstance(extend.request, EditRequest) and extend.request.song == f"00000001{SONG[8:]}"
    assert (stems.action, stems.song) == ("stems", f"00000002{SONG[8:]}")


def test_batch_rejects_unknown_music_action(tmp_path: Path) -> None:
    path = tmp_path / "jobs.jsonl"
    path.write_text(json.dumps({"kind": "music", "action": "remaster", "song": "x"}))
    with pytest.raises(b.BatchError, match="action"):
        b.load_jobs(path)


def test_music_group_defaults_to_create() -> None:
    runner = CliRunner()
    short = runner.invoke(main, ["music", "--bpm", "0", "calm piano"])
    assert "bpm must be between" in short.output
    listed = runner.invoke(main, ["music", "--help"])
    assert "stems" in listed.output and "chat" in listed.output


def test_result_kinds_use_flow_music_op_types() -> None:
    from studiowright.music import page

    assert {"audio__create_song", "create_song", "lyria__generate_song"} <= page.SONG_KINDS
    assert {"audio__render_edit", "lyria__edit_song", "lyria__generate_song"} <= page.EDIT_KINDS
    assert {"audio__apply_effect", "audio__trim_song", "trim_song"} <= page.TRIM_KINDS
    assert {"audio__split_stems", "split_stems"} <= page.STEM_KINDS


def test_turn_merges_mono_conversation_messages() -> None:
    turn = Turn()
    turn.merge_messages(
        [
            {
                "kind": "response",
                "timestamp": "2026-01-01T00:00:00Z",
                "parts": [{"part_kind": "text", "content": "Old turn"}],
            },
            {
                "kind": "response",
                "timestamp": "2026-12-17T05:00:00Z",
                "parts": [
                    {"part_kind": "text", "content": "New song ready."},
                    {
                        "part_kind": "tool-call",
                        "tool_name": "lyria__generate_song_async",
                        "tool_call_id": "tc1",
                        "args": {"song_plan_id": "sp1"},
                    },
                    {
                        "part_kind": "tool-call",
                        "tool_name": "synthetic__suggest_actions",
                        "tool_call_id": "tc2",
                        "args": {"action1": "Make it faster"},
                    },
                ],
            },
        ],
        since=1797480000.0,  # 2026-12-17T04:00:00Z
    )
    assert turn.texts == ["New song ready."]
    assert [c["tool"] for c in turn.tool_calls] == ["lyria__generate_song_async"]
    assert turn.suggestions == ["Make it faster"]


async def test_watch_handles_mono_conversation_and_clips() -> None:
    with Watch(_QuietPage(), kinds=SONG_KINDS) as watch:  # type: ignore[arg-type]
        watch.submitted = 1
        watch.bodies.append(
            (
                "/mono/conversation",
                200,
                json.dumps({"job_id": "j1", "conversation_id": "c1"}),
            )
        )
        watch.bodies.append(
            (
                "/clips",
                200,
                json.dumps(
                    {
                        "clips": {
                            SONG: {
                                "id": SONG,
                                "op_type": "lyria__generate_song",
                                "duration": {"status": "completed", "value": "60.2"},
                                "audio_url": f"https://media.flowmusic.app/clips/{SONG}.m4a",
                            }
                        }
                    }
                ),
            )
        )
        watch.bodies.append(
            (
                "/mono/conversations/c1?since=m1",
                200,
                json.dumps(
                    {
                        "id": "c1",
                        "messages": [
                            {
                                "kind": "response",
                                "timestamp": "2099-01-01T00:00:00Z",
                                "parts": [{"part_kind": "text", "content": "Done."}],
                            }
                        ],
                    }
                ),
            )
        )
        await watch.wait(timeout_s=5, min_clips=1, need_turn=True, settle_s=0.05)
    assert watch.turn.conversation_id == "c1"
    assert watch.turn.texts == ["Done."]
    assert [c.clip_id for c in watch.ready_clips()] == [SONG]


class _QuietPage:
    """A page that never sends or receives anything."""

    def on(self, *_: Any) -> None:
        pass

    def remove_listener(self, *_: Any) -> None:
        pass


async def test_watch_reports_a_job_that_never_started() -> None:
    from studiowright.music.page import NotStarted, Watch

    with Watch(_QuietPage()) as watch, pytest.raises(NotStarted):  # type: ignore[arg-type]
        await watch.wait(timeout_s=10, min_clips=1, need_turn=True, start_s=0.5)


def test_lyria_3_pro_is_inactive_but_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("STUDIOWRIGHT_ALLOW_RETIRED", raising=False)
    with pytest.raises(OptionError, match="withdrew it in December 2026; use lyria-4"):
        MusicRequest.build("pop", model="lyria-3-pro")
    monkeypatch.setenv("STUDIOWRIGHT_ALLOW_RETIRED", "1")
    assert MusicRequest.build("pop", model="lyria-3-pro").model is MusicModel.LYRIA_3_PRO


async def test_a_song_counts_as_done_when_its_status_is_no_longer_asked_for() -> None:
    """ "Make another take" reads the status once ("queued") and then only the song."""
    clip = {
        "id": SONG,
        "op_id": "op-1",
        "op_type": "lyria__generate_song",
        "duration": {"status": "completed", "value": "30.04"},
        "wav_url": f"https://media.flowmusic.app/clips/{SONG}.wav",
    }
    with Watch(_QuietPage(), kinds=SONG_KINDS) as watch:  # type: ignore[arg-type]
        watch.submitted = 1
        status = {"operation_id": "op-1", "status": "queued", "clip_id": None}
        for path, body in (
            ("/mono/tool-call", {"job_id": "j1", "conversation_id": "c1"}),
            ("/audio-create-song-status/op-1", status),
            ("/clips", {"clips": {SONG: clip}}),
        ):
            watch.bodies.append((path, 200, json.dumps(body)))
        watch.bodies.append(
            ("/messages/j1/stream?last_id=0", 200, "event: final\ndata: {}\n\n"),
        )
        await watch.wait(timeout_s=5, min_clips=1, settle_s=0.05)
    assert [c.clip_id for c in watch.ready_clips()] == [SONG]


async def test_the_previous_jobs_song_is_not_taken_for_a_new_one() -> None:
    ahead = timedelta(seconds=90)  # Flow Music's clock runs ahead of this computer's
    server_now = datetime.now(UTC) + ahead
    with Watch(_QuietPage()) as watch:  # type: ignore[arg-type]
        reply = SimpleNamespace(
            url="https://www.flowmusic.app/__api/clips",
            headers={"date": format_datetime(server_now, usegmt=True)},
        )
        watch._on_response(reply)  # type: ignore[arg-type]
        await watch.drain()

        def made(seconds: int) -> Clip:
            created = (server_now + timedelta(seconds=seconds)).isoformat()
            return Clip(SONG, None, 30, "u", None, created_at=created)

        assert not watch._wanted(made(-12))
        assert watch._wanted(made(5))


async def test_the_producers_live_stream_gives_the_reply_and_the_end_of_the_turn() -> None:
    chat = ChatStream()
    old = 'event: run_started\ndata: {"run_id": "r0", "job_id": "j0"}\n\n'
    chat.feed("1", old.encode())
    with Watch(_QuietPage(), chat=chat) as watch:  # type: ignore[arg-type]
        part = {"part_kind": "text", "content": "Çay hazır."}
        events = [
            ("run_started", {"run_id": "r1", "job_id": "j1"}),
            ("part_finalized", {"run_id": "r0", "part": {**part, "content": "older"}}),
            ("part_finalized", {"run_id": "r1", "part": part}),
            ("run_ended", {"run_id": "r1", "outcome": "completed"}),
        ]
        text = "".join(
            f"event: {name}\r\ndata: {json.dumps(data, ensure_ascii=False)}\r\n\r\n"
            for name, data in events
        )
        raw = (text + ": ping\r\n\r\n").encode()
        # Chunks split anywhere, also inside a character.
        for start in range(0, len(raw), 7):
            chat.feed("1", raw[start : start + 7])
        await watch.wait(timeout_s=5, need_turn=True, settle_s=0.05)
    assert watch.turn.texts == ["Çay hazır."]
    assert watch.finished_jobs == {"j1"}


def test_the_chat_is_busy_between_a_runs_start_and_end() -> None:
    chat = ChatStream()
    assert not chat.busy
    for event, data, busy in (
        ("snapshot", {"run": {"run_id": "r"}}, True),
        ("run_ended", {"run_id": "r"}, False),
        ("run_started", {"run_id": "s"}, True),
        ("part_finalized", {"run_id": "s"}, True),
        ("run_ended", {"run_id": "s"}, False),
        ("snapshot", {"run": None}, False),
    ):
        chat.feed("1", f"event: {event}\ndata: {json.dumps(data)}\n\n".encode())
        assert chat.busy is busy


async def test_uploads_and_deleted_songs_do_not_hold_up_the_wait() -> None:
    mine = {"id": SONG, "op_type": "audio_upload", "duration": {"status": "completed"}}
    with Watch(_QuietPage()) as watch:  # type: ignore[arg-type]
        for path, body in (
            ("/producer/upload-audio", {"id": SONG}),
            (f"/producer/upload-audio/{SONG}/upload-check-status", {"status": "complete"}),
            ("/clips/auth-user?limit=5", {"clips": [mine]}),
            ("/clips", {"clips": {"gone": {"id": "gone"}}}),
        ):
            watch.bodies.append((path, 200, json.dumps(body)))
        await watch.wait(timeout_s=5, until=lambda w: bool(w.uploads), settle_s=0.05)
    assert watch.uploads[SONG][0] == "complete" and not watch.clips
