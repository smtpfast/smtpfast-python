"""Translate SDK failures into actionable, JSON-compatible tool results."""

from __future__ import annotations

import math
from typing import Any

from .._core import _retry_after
from .._errors import APIError

_HINTS = {
    "recipient_not_allowed": (
        "This API key may only email the recipients on its allowlist. Do not retry with the same recipients; "
        "tell the user which addresses were refused."
    ),
    "inbox_not_allowed": "This API key cannot use this inbox or send from this address. Do not retry; tell the user.",
    "key_send_limit": (
        "This API key reached its own send limit. Do not retry before retry_after_seconds; write a draft instead or tell the user."
    ),
    "key_restricted": "This API key has limits that do not allow this action. Tell the user.",
}

_STATUS = {
    400: ("bad_request", "The request was not valid. Fix the input and try again."),
    401: ("unauthorized", "The API key is missing or not valid. Tell the user; retrying will not help."),
    403: ("forbidden", "The API key does not allow this. If sending was refused, write a draft instead."),
    404: ("not_found", "Not found. Check the id; list_inbox_threads and get_thread return valid ids."),
    409: ("conflict", "It changed or conflicts with another request. Read it again before retrying."),
    413: ("too_large", "The request is too large. Make it shorter."),
    422: ("unprocessable", "The API could not accept the input. Read the message, fix the input and try again."),
    429: ("rate_limited", "Rate limited. Wait before trying again."),
}


def tool_error(status: int | None, code: str, message: str, **details: Any) -> dict[str, Any]:
    return {"ok": False, "error": {"status": status, "code": code, "message": message, **details}}


def api_error(err: APIError) -> dict[str, Any]:
    body = err.body if isinstance(err.body, dict) else {}
    status = err.status
    default, hint = _STATUS.get(status, ("server_error" if status >= 500 else f"http_{status}", None))
    code = body["code"] if isinstance(body.get("code"), str) else default
    message = body["error"] if isinstance(body.get("error"), str) else str(err)
    details: dict[str, Any] = {}
    if hint := _HINTS.get(code, hint):
        details["hint"] = hint
    retry = _retry_after(err.headers.get("Retry-After"))
    if retry is not None:
        details["retry_after_seconds"] = math.ceil(retry)
    if isinstance(body.get("recipients"), list):
        details["recipients"] = [r for r in body["recipients"] if isinstance(r, str)]
    return tool_error(status, code, message, **details)
