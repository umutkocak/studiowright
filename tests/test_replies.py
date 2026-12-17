"""Reply readers, against synthetic payloads shaped like Flow's (captured 2026-10-10)."""

from __future__ import annotations

from studiowright.flow import replies as r

PROJECT = "00000000-0000-4000-8000-000000000001"
IMG = "6b571002-6626-49c6-83d8-af39056616fa"
IMG2 = "4cb814e3-22b6-4e2f-975a-208480554779"
WF = "7206ba83-5c0d-41e9-a4c1-d7b39057a6ae"
CLIP = "bd5e42da-d072-4f7c-8b6b-92f51df4fe6a"
CLIP_WF = "ba23d35a-90c4-44ad-aaa8-af602d338ebc"


def image_url(media_id: str) -> str:
    return f"https://flow-content.google/image/{media_id}?Expires=1&Signature=abc"


def image_tuple(media_id: str, size: list[int]) -> list:
    details = [
        None,
        116168830,
        None,
        None,
        None,
        None,
        1,
        "prompt",
        36,
        None,
        None,
        WF,
        None,
        image_url(media_id),
        3,
        [None, None, [["prompt", None, [[["prompt"]]]]], []],
        None,
        WF,
    ]
    return [media_id, None, WF, None, None, None, details, None, size]


def test_image_results_reads_ids_urls_and_sizes() -> None:
    payload = [
        [image_tuple(IMG, [1376, 768]), image_tuple(IMG2, [768, 1376])],
        [[WF, None, None, ["Green teapot", [1, 2]], PROJECT]],
    ]
    results = r.image_results(payload)
    assert [(x.media_id, x.width, x.height) for x in results] == [
        (IMG, 1376, 768),
        (IMG2, 768, 1376),
    ]
    assert results[0].url == image_url(IMG)


def test_image_results_empty_for_unrelated_payload() -> None:
    assert r.image_results([[None, 1, ["text"]]]) == []


def test_upload_result_reads_media_id_and_name() -> None:
    payload = [
        [
            IMG,
            PROJECT,
            WF,
            None,
            None,
            [[1, 2]],
            [None, [None, None, None, None, 0, None, "image/jpeg"], [64, 64]],
        ],
        [WF, None, None, ["probe-red.png", [1, 2], None, None, IMG], PROJECT],
    ]
    result = r.upload_result(payload)
    assert result.media_id == IMG
    assert result.name == "probe-red.png"


def test_upload_result_rejects_shape_without_id() -> None:
    try:
        r.upload_result([["not-an-id"]])
    except ValueError:
        return
    raise AssertionError("expected ValueError")


def video_record(status: int, with_url: bool) -> list:
    details = [None] * 14
    details[8] = [status]
    media_info = [[None] * 13]
    if with_url:
        media_info[0][8] = f"https://flow-content.google/video/{CLIP}?Expires=1&Signature=x"
        details[10] = f"https://flow-content.google/image/{CLIP}?Expires=1&Signature=y"
    return [CLIP, PROJECT, CLIP_WF, None, None, details, None, media_info]


def served_record(media_id: str, status: int, size: list[int] | None) -> list:
    """An image's record as Flow sends it since December 2026 (captured 2026-12-17)."""
    details = [[1_797_498_806, 673_660_000], None, None, None, None, None, ["prompt"], None]
    details += [[status], 1]
    file = [None, 1824015312, None, None, None, None, None, "prompt", 38]
    if size is None:
        return [media_id, PROJECT, WF, None, None, details, [file]]
    details += [SERVED, None, None, 2_737_280]
    return [media_id, PROJECT, WF, None, None, details, [file, None, size, None, None, [SERVED]]]


SERVED = "https://lh3.googleusercontent.com/asb/EXAMPLE_serving-token"


def test_media_records_follow_a_clip_from_queue_to_signed_url() -> None:
    queued = r.media_records([None, 120, [[CLIP, PROJECT]], [[video_record(6, False)]]])
    assert [(v.media_id, v.status, v.url) for v in queued] == [(CLIP, 6, None)]
    done = r.media_records([[video_record(3, True)]], project_id=PROJECT)
    assert done[0].status == r.STATUS_DONE
    assert done[0].url and done[0].url.startswith(r.VIDEO_URL_PREFIX)
    assert done[0].workflow_id == CLIP_WF


def test_media_records_follow_an_image_to_its_serving_token() -> None:
    queued = r.media_records([[served_record(IMG, 6, None)]], PROJECT)[0]
    assert (queued.status, queued.url, queued.width) == (r.STATUS_QUEUED, None, None)
    done = r.media_records([[served_record(IMG, 3, [2720, 1530])], 52], PROJECT)[0]
    assert (done.status, done.url, done.width, done.height) == (3, SERVED, 2720, 1530)
    assert done.created == 1_797_498_806 + 0.67366


def test_served_url_asks_for_the_full_size_and_ignores_other_urls() -> None:
    assert r.served_url(f"{SERVED}=s512-rw", "image") == f"{SERVED}=s0"
    assert r.served_url(SERVED, "video") == f"{SERVED}=mm,22,18"
    assert r.served_url(image_url(IMG), "image") is None
    assert r.served_url("https://evil.example/asb/x", "image") is None


def test_media_records_filter_by_project() -> None:
    assert (
        r.media_records(
            [[video_record(3, True)]], project_id="00000000-0000-0000-0000-000000000000"
        )
        == []
    )


def test_media_urls_groups_by_media_id() -> None:
    payload = [
        [
            f"https://flow-content.google/video/{CLIP}?a=1",
            f"https://flow-content.google/image/{CLIP}?b=2",
            image_url(IMG),
        ]
    ]
    urls = r.media_urls(payload)
    assert set(urls[CLIP]) == {"video", "image"}
    assert set(urls[IMG]) == {"image"}


def test_image_results_carry_workflow_ids() -> None:
    payload = [[image_tuple(IMG, [1376, 768])]]
    assert r.image_results(payload)[0].workflow_id == WF


def test_workflow_ids_from_records() -> None:
    assert r.workflow_ids([[video_record(3, True)]]) == {CLIP: CLIP_WF}


def test_account_credits() -> None:
    assert r.account_credits([427, 8, 9, 3, None, 427, [1800000000, 5]]) == 427
    assert r.account_credits([True, 1]) is None
    assert r.account_credits([]) is None
    assert r.account_credits({"credits": 5}) is None


def test_media_records_carry_the_files_size_and_flows_reason() -> None:
    done = r.media_records([[served_record(IMG, 3, [2720, 1530])]], PROJECT)[0]
    assert (done.size_bytes, done.error) == (2_737_280, None)
    failed = served_record(IMG, 4, None)
    failed[5][8] = [4, [3, "The prompt may violate our policies."]]
    record = r.media_records([[failed]], PROJECT)[0]
    assert (record.status, record.error) == (4, "The prompt may violate our policies.")
