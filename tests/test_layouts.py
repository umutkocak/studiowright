"""Which prompt box layout a page has, told from its components, without a live browser."""

import re

import pytest

from studiowright.errors import PageChanged, ProjectNotFound
from studiowright.flow import selectors as s
from studiowright.flow.page import FlowPage


class FakeLocator:
    def __init__(self, count: int, on_click=None) -> None:
        self._count = count
        self._on_click = on_click

    @property
    def first(self) -> "FakeLocator":
        return self

    async def count(self) -> int:
        return self._count

    async def is_visible(self) -> bool:
        return self._count > 0

    async def click(self, **_options) -> None:
        if self._on_click is not None:
            self._on_click()


class FakePage:
    """A page holding ``present`` selectors (each once); everything else is absent."""

    def __init__(self, url: str, *present: str, after_click=None) -> None:
        self.url = url
        self.present = set(present)
        #: What the page holds after a click on a selector.
        self.after_click = after_click or {}
        self.clicked: list[str] = []

    def locator(self, selector: str) -> FakeLocator:
        def click() -> None:
            self.clicked.append(selector)
            if selector in self.after_click:
                self.present = set(self.after_click[selector])

        return FakeLocator(int(selector in self.present), click)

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
        # The agent box alone, when no side panel could be closed to bring it back.
        ((s.AGENT_BOX,), True),
    ],
)
async def test_direct_layout_is_told_from_the_boxes(present, direct):
    assert await FlowPage(FakePage(PROJECT, *present), "p1").direct() is direct


async def test_the_agent_box_alone_is_ready():
    page = FakePage(PROJECT, s.AGENT_BOX, s.COMPOSER)
    await FlowPage(page, "p1").ready(timeout_s=0.5)


async def test_the_agent_side_panel_is_closed_and_the_agent_switched_off():
    # Issue #6: a classic account with its agent on and the side panel open has no
    # flow-prompt-box and no slash commands; closing the panel brings the classic box back.
    page = FakePage(
        PROJECT,
        s.AGENT_BOX,
        s.COMPOSER,
        s.AGENT_PANEL_CLOSE,
        after_click={
            s.AGENT_PANEL_CLOSE: (s.CLASSIC_BOX, s.AGENT_BOX, s.COMPOSER, s.AGENT_ON),
            s.AGENT_ON: (s.CLASSIC_BOX, s.COMPOSER, s.SETTINGS_BUTTON),
        },
    )
    flow = FlowPage(page, "p1")
    await flow.ready(timeout_s=2)
    assert page.clicked == [s.AGENT_PANEL_CLOSE, s.AGENT_ON]
    assert not await flow.direct()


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
