"""Which prompt box layout a page has, told from its components, without a live browser."""

import re

import pytest

from studiowright.errors import PageChanged, ProjectNotFound
from studiowright.flow import selectors as s
from studiowright.flow.page import FlowPage


class FakeLocator:
    def __init__(self, count: int) -> None:
        self._count = count

    @property
    def first(self) -> "FakeLocator":
        return self

    async def count(self) -> int:
        return self._count

    async def is_visible(self) -> bool:
        return self._count > 0

    async def click(self) -> None:
        pass


class FakePage:
    """A page holding ``present`` selectors (each once); everything else is absent."""

    def __init__(self, url: str, *present: str) -> None:
        self.url = url
        self.present = set(present)

    def locator(self, selector: str) -> FakeLocator:
        return FakeLocator(int(selector in self.present))

    async def evaluate(self, _script: str) -> dict[str, str]:
        return {"csrf": "signed-in"}

    async def wait_for_timeout(self, _ms: float) -> None:
        pass


PROJECT = "https://flow.google.com/project/p1"


@pytest.mark.parametrize(
    ("present", "direct"),
    [
        ((s.CLASSIC_BOX,), False),
        # The classic box with its agent switched on holds an agent box: still classic.
        ((s.CLASSIC_BOX, s.AGENT_BOX), False),
        ((s.DIRECT_BOX, s.CLASSIC_BOX, s.AGENT_BOX), True),
        # The agent box alone, in the agent panel (reported 2026-12-18).
        ((s.AGENT_BOX,), True),
    ],
)
async def test_direct_layout_is_told_from_the_boxes(present, direct):
    assert await FlowPage(FakePage(PROJECT, *present), "p1").direct() is direct


async def test_the_agent_box_alone_is_ready():
    page = FakePage(PROJECT, s.AGENT_BOX, s.COMPOSER)
    await FlowPage(page, "p1").ready(timeout_s=0.5)


async def test_a_page_without_a_prompt_box_still_times_out():
    with pytest.raises(PageChanged, match="did not become ready"):
        await FlowPage(FakePage(PROJECT), "p1").ready(timeout_s=0.3)


async def test_an_unknown_project_fails_at_once_and_says_what_to_do():
    page = FakePage("https://flow.google.com/404?reason=project")
    with pytest.raises(ProjectNotFound, match="sw project create") as caught:
        await FlowPage(page, "p1").ready(timeout_s=30)
    assert caught.value.charged == "no"
    assert caught.value.next_step == "fix_input"


def test_prompt_box_selectors_cover_both_boxes():
    # A selector scoped to the classic box alone would miss the agent box on its own.
    for name in dir(s):
        value = getattr(s, name)
        if (
            name.isupper()
            and isinstance(value, str)
            and name not in ("CLASSIC_BOX", "DIRECT_BOX")
            and re.search(r"flow-prompt-box(?![-\w])", value)
        ):
            assert s.BOX in value, name
