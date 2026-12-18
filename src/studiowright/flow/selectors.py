"""Locale-proof handles for Flow's UI: icon ligatures, roles, component tags and classes.

Visible text and aria-labels are translated, so they are never used except for tokens
Flow does not translate (model names, ``x2``, ``720p``, ``2K``). Measured on
flow.google.com on 2026-10-10 and again after the December redesign (2026-12-17).

Two layouts are live. The *classic* prompt box always shows its settings button and picks
image or video inside the settings pane. The *direct* one (an early release for Ultra
accounts, December 2026) is an agent chat whose box only generates directly after a slash
command, ``/image``, ``/video`` or ``/animate``; the command then shows as a chip and brings
the same settings button.

The direct box is a ``flow-creative-agent-prompt-box`` inside the classic
``flow-prompt-box``. The classic layout shows the same agent box while its agent is on, and
moves it into Flow's side panel (``flow-agent-panel``) when the panel is open; then the page
has no ``flow-prompt-box`` at all. :data:`BOX` matches either box.
"""

from __future__ import annotations


def icon(name: str) -> str:
    """Anything containing the Material icon ligature ``name``."""
    return f":has(mat-icon:text-is('{name}'))"


CLASSIC_BOX = "flow-prompt-box"
#: The agent's prompt box: inside the classic box, or on its own in the agent panel.
AGENT_BOX = "flow-creative-agent-prompt-box"
BOX = f":is({CLASSIC_BOX}, {AGENT_BOX})"
SETTINGS_BUTTON = f"{BOX} .settings-trigger-button"
#: The direct layout's prompt box.
DIRECT_BOX = f"{CLASSIC_BOX}.is-agent-centric"
COMMAND_OPTION = "flow-direct-command-menu [role='option']"
COMMAND_CHIP = f"{BOX} .direct-command-chip"
COMMAND_REMOVE = f"{BOX} button.direct-command-chip-remove"
#: The classic layout's agent: a side panel and a switch in the prompt box (a chip until
#: November 2026). The settings button appears once both are off. The panel's close button
#: has had two icons; while the panel is open, the prompt box sits inside it.
AGENT_PANEL_CLOSE = (
    f"flow-agent-panel button.header-action{icon('close')}, "
    f"flow-agent-panel button{icon('right_panel_close')}"
)
AGENT_ON = f"button.agent-mode-chip.agent-mode-chip-checked, {BOX} button.switch{icon('spark')}"
OVERLAY = ".cdk-overlay-pane"
SETTINGS_PANE = f"{OVERLAY}:has(flow-prompt-box-settings), {OVERLAY}:has([role='radiogroup'])"
RADIO = "[role='radio']"
MENU_ITEM = "[role='menuitem']"
MENU_ITEM_RADIO = "[role='menuitemradio']"
ASPECT_MENU_BUTTON = "button.aspect-ratio-menu-trigger"
ASPECT_MENU_VALUE = ".aspect-ratio-menu-trigger-label"
MODEL_MENU_BUTTON = f"button:not(.aspect-ratio-menu-trigger){icon('arrow_drop_down')}"
#: A model menu entry's name; a caption beside it may say when the model retires.
MODEL_LABEL = "span.label"
MODEL_CAPTION = "span.caption"
#: Omni 1.2 picks its length (3-15 s) with a slider instead of radios (seen 2026-11-07).
DURATION_SLIDER = "flow-duration-slider input[type='range']"
DURATION_VALUE = "flow-duration-slider .duration-slider-value"
#: The low / medium / high buttons have translated texts, so they are told apart by order.
THINKING_RADIO = ".settings-thinking-level-heading + flow-toggles [role='radio']"
#: The price line; its link holds the number, whatever the language.
PRICE = "flow-credit-cost-label .credit-cost-link"

COMPOSER = f"{BOX} [contenteditable='true']"
#: Not the command chip's own close button: without its chip the direct box talks to the agent.
BOX_CLEAR = f"{BOX} button:not(.direct-command-chip-remove){icon('close')}"
SUBMIT = f"{BOX} button{icon('arrow_forward')}"
BOUND_CHIP = f"{BOX} button.chip-container:has(img)"
MENTION_CHIP = f"{BOX} .mention-chip"
EMPTY_SLOT = f"{BOX} button.empty-chip"

PICKER_ITEM = f"{OVERLAY} .asset-item"
#: The prompt box's own add button: a picker of the project's media, with search.
PICKER_OPEN = f"{BOX} button{icon('add')}"
PICKER_SEARCH = f"{OVERLAY} input"
PICKER_ADD = f"{OVERLAY} button.detail-add-to-prompt-btn"

#: The project grid is a virtual scroller: only tiles near the viewport exist.
GRID_SCROLLER = ".cdk-virtual-scrollable"
IMAGE_TILE = "flow-image-tile"
VIDEO_TILE = "flow-video-tile"
TILE_MENU = f"button{icon('more_vert')}"
MENU_ADD_TO_PROMPT = f"{OVERLAY} {MENU_ITEM}{icon('add_2')}"
MENU_ANIMATE = f"{OVERLAY} {MENU_ITEM}{icon('motion_blur')}"
MENU_DOWNLOAD = f"{OVERLAY} {MENU_ITEM}{icon('download')}"
#: The upload entry of the prompt box's media picker.
PICKER_UPLOAD = f"{OVERLAY} button{icon('upload')}"

#: The download button in a medium's edit view (top toolbar).
EDIT_DOWNLOAD = f"button{icon('download')}"
#: The medium's display name in its edit view (an inline text field; Flow saves it on Enter).
EDIT_TITLE = "input.editable-text-input"

COOKIE_REJECT = "button.glue-cookie-notification-bar__reject"
DIALOG_CLOSE = f"[role='dialog'] button{icon('close')}"
#: "What's new" dialogs and feature tours cover the page until they are clicked through.
TOUR_BUTTON = ".walkthrough-dialog button.walkthrough-action-button"
CREDITS_WARNING = "button.prompt-warning-button"

MODE_IMAGE = "image"
MODE_VIDEO = "videocam"
#: Only a command of the direct layout; the classic one has a frames mode inside video.
MODE_ANIMATE = "motion_blur"


def media_image(media_id: str) -> str:
    return f"img[data-media-id='{media_id}']"
