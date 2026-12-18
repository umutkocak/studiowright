"""What can go wrong, said so that a script or an agent can act on it.

Every error answers two questions besides what happened: were credits spent (``charged``),
and what to do next (``next_step``). The CLI prints both with ``--json`` and exits with the
class's ``exit_code``; the MCP server adds them to the message.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from typing import Any, Literal

Charged = Literal["no", "maybe", "yes"]
NextStep = Literal["retry", "wait", "recover", "fix_input", "other_model", "sign_in", "report"]


class FlowError(RuntimeError):
    """Flow (or Flow Music) did not do what was asked."""

    exit_code = 1
    next_step: NextStep = "retry"
    #: None until known; a job sets it from whether anything had been submitted.
    charged: Charged | None = None
    job_id: str | None = None
    media_ids: Sequence[str] = ()
    retry_after_s: float | None = None


class NotSignedIn(FlowError):
    """The profile has no signed-in session."""

    exit_code = 3
    next_step: NextStep = "sign_in"
    charged: Charged | None = "no"


class UnusualActivity(FlowError):
    """Flow refused with an unusual-activity error; the profile must cool down."""

    exit_code = 10
    next_step: NextStep = "wait"
    charged: Charged | None = "no"


class CoolingDown(FlowError):
    """Flow asked this profile to slow down; nothing may be submitted yet."""

    exit_code = 10
    next_step: NextStep = "wait"
    charged: Charged | None = "no"

    def __init__(self, until: float) -> None:
        self.until = until
        self.retry_after_s = max(0.0, until - time.time())
        minutes = max(1, round(self.retry_after_s / 60))
        super().__init__(
            f"Flow reported unusual activity; this profile is cooling down for ~{minutes} min"
        )


class QuotaReached(FlowError):
    """The account's daily quota for the model is used up."""

    exit_code = 11
    next_step: NextStep = "other_model"
    charged: Charged | None = "no"


class GenerationRefused(FlowError):
    """Flow refused the generation, e.g. for its content policy. Flow does not charge, or
    gives the credits back."""

    exit_code = 12
    next_step: NextStep = "fix_input"
    charged: Charged | None = "no"


class OverBudget(FlowError):
    """The clip costs more than ``max_credits``, or its price could not be read."""

    exit_code = 13
    next_step: NextStep = "fix_input"
    charged: Charged | None = "no"


class NotReady(FlowError):
    """A submitted job was not finished in time; it may still finish in Flow."""

    exit_code = 14
    next_step: NextStep = "recover"
    charged: Charged | None = "maybe"


class NotDelivered(FlowError):
    """Flow made the media, but the files did not arrive."""

    exit_code = 14
    next_step: NextStep = "recover"
    charged: Charged | None = "yes"


class PageChanged(FlowError):
    """A part of Flow's page was not where StudioWright expects it."""

    exit_code = 15
    next_step: NextStep = "report"


class AssetNotFound(FlowError):
    """The media id is not in this project."""

    exit_code = 16
    next_step: NextStep = "fix_input"


class ProjectNotFound(FlowError):
    """Flow has no such project for this account (deleted, or another account's)."""

    exit_code = 16
    next_step: NextStep = "fix_input"
    charged: Charged | None = "no"


class UpscaleRefused(FlowError):
    """Flow refused to upscale a download; ``unusual`` when it was an unusual-activity
    refusal, after which upscales must pause."""

    exit_code = 10
    next_step: NextStep = "wait"
    charged: Charged | None = "no"

    def __init__(self, message: str, unusual: bool) -> None:
        super().__init__(message)
        self.unusual = unusual


class PartialUpload(FlowError):
    """Some files of an upload finished and some did not; ``results`` are the finished ones,
    so they can be recorded and not uploaded again."""

    charged: Charged | None = "no"

    def __init__(self, message: str, results: list[Any]) -> None:
        super().__init__(message)
        self.results = results


def describe(exc: BaseException) -> dict[str, Any]:
    """The error as data: what, charged, next step, and how to find the job again."""
    text = str(exc).strip() or type(exc).__name__
    if not isinstance(exc, FlowError):
        # Input errors (a bad option, a missing file) happen before anything is sent.
        known = isinstance(exc, ValueError | FileNotFoundError)
        return {
            "error": type(exc).__name__,
            "message": text if known else text.splitlines()[0],
            "charged": getattr(exc, "charged", None) or ("no" if known else "maybe"),
            "next_step": "fix_input" if known else "retry",
            "exit_code": 2 if known else 1,
        }
    details: dict[str, Any] = {
        "error": type(exc).__name__,
        "message": text,
        "charged": exc.charged or "no",
        "next_step": exc.next_step,
        "exit_code": exc.exit_code,
    }
    if exc.retry_after_s:
        details["retry_after_s"] = round(exc.retry_after_s)
    if exc.job_id:
        details["job_id"] = exc.job_id
    if exc.media_ids:
        details["media_ids"] = list(exc.media_ids)
    return details
