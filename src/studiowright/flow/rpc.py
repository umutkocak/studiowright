"""Token-free calls Flow's page makes for itself, sent from the page with its own session.

Only calls that carry no reCAPTCHA token belong here: project creation, a medium's signed
URLs and the credit balance. Everything that generates or uploads goes through Flow's UI
(see "Safety decision" in docs/notes/flow.md).
"""

from __future__ import annotations

import random
from typing import Any

from playwright.async_api import Page

from studiowright.flow import batchexecute as be

#: ``jHPbke`` creates a project; ``as29s`` gives one medium's record with fresh signed URLs;
#: ``nzlxg`` gives the account's credits.
CREATE_PROJECT = "jHPbke"
MEDIUM = "as29s"
CREDITS = "nzlxg"

SESSION_JS = r"""
() => {
  const wiz = window.WIZ_global_data || {};
  return { sid: wiz.FdrFJe || null, build: wiz.cfb2h || null, csrf: wiz.SNlM0e || null,
           locale: document.documentElement.lang || 'en' };
}
"""

FETCH_JS = r"""
async ([url, body]) => {
  const response = await fetch(url, {
    method: 'POST', credentials: 'include',
    headers: {
      'content-type': 'application/x-www-form-urlencoded;charset=UTF-8',
      'x-same-domain': '1',
    },
    body,
  });
  return { status: response.status, text: await response.text() };
}
"""


class NotSignedIn(RuntimeError):
    """The page carries no signed-in session."""


async def call(page: Page, rpc_id: str, payload: Any, source_path: str = "/") -> Any:
    """The decoded reply of one token-free RPC."""
    info = await page.evaluate(SESSION_JS)
    if not info["csrf"]:
        raise NotSignedIn("Flow did not load a signed-in session; run `sw auth login`")
    session = be.Session(info["sid"], info["build"], info["csrf"], info["locale"])
    url = be.request_url(
        rpc_id, session, source_path=source_path, request_id=random.randint(10_000, 99_999)
    )
    result = await page.evaluate(FETCH_JS, [url, be.request_body(rpc_id, payload, session.csrf)])
    return be.parse_reply(result["text"], rpc_id)
