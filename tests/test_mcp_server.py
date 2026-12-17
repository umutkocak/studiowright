"""The MCP server, called the way a client calls it."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from studiowright import mcp_server
from studiowright.errors import GenerationRefused


async def test_options_tell_active_from_inactive_models() -> None:
    options = await mcp_server.flow_options()
    assert options["video"]["models"] == ["omni-flash-1.2", "veo-lite"]
    assert set(options["video"]["inactive"]) == {"omni-flash", "veo-fast", "veo-quality"}
    assert options["image"]["thinking"]["nano-banana-3"]["default"] == "medium"
    json.dumps(options)


async def test_a_withdrawn_models_reason_reaches_the_caller() -> None:
    call = {"prompt": "x", "model": "omni-flash"}
    with pytest.raises(ToolError, match=r"inactive: Google withdrew it .* use omni-flash-1"):
        await mcp_server.server.call_tool("flow_generate_video", call)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (GenerationRefused("Flow refused: policy"), 'Flow refused: policy\n{"error": "Gen'),
        (GenerationRefused("x"), '"charged": "no", "next_step": "fix_input"'),
        (KeyError("clip"), "KeyError: 'clip'"),
    ],
)
async def test_failures_keep_their_reason(
    monkeypatch: pytest.MonkeyPatch, error: Exception, message: str
) -> None:
    class Broken:
        def __init__(self, _profile: str) -> None: ...

        async def __aenter__(self) -> Any:
            raise error

        async def __aexit__(self, *_: object) -> None: ...

    monkeypatch.setattr(mcp_server, "Studio", Broken)
    with pytest.raises(ToolError) as caught:
        await mcp_server.server.call_tool("flow_credits", {})
    assert message in str(caught.value)


async def test_every_tool_keeps_its_parameters() -> None:
    tools = {t.name: t for t in await mcp_server.server.list_tools()}
    assert len(tools) == 22
    image = tools["flow_generate_image"]
    schema = getattr(image, "input_schema", None) or image.inputSchema
    assert {"prompt", "model", "aspect", "resolution", "thinking"} <= set(schema["properties"])


def test_no_spend_leaves_out_every_tool_that_costs_credits() -> None:
    code = (
        "import asyncio; from studiowright import mcp_server as m; "
        "m.server.run = lambda *_: None; m.run(no_spend=True); "
        "print(*sorted(t.name for t in asyncio.run(m.server.list_tools())))"
    )
    names = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    assert not set(names) & set(mcp_server.SPENDING)
    assert {"flow_generate_image", "flow_download", "music_stems"} <= set(names)
