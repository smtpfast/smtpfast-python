"""The small subset of JSON Schema used by the inbox tools."""

from __future__ import annotations

from typing import Any

Schema = dict[str, Any]


def _object(required: list[str], **properties: Schema) -> Schema:
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def _string(description: str, **limits: int) -> Schema:
    return {"type": "string", "description": description, **limits}


def _recipients(description: str, **limits: int) -> Schema:
    return {
        "type": "array",
        "description": description,
        "items": {"type": "string", "minLength": 3, "maxLength": 320},
        "maxItems": 50,
        **limits,
    }


def message_schema(*, send: bool) -> Schema:
    return _object(
        ["to", "subject", "text"],
        to=_recipients("Recipient email addresses", minItems=1),
        cc=_recipients("Cc addresses"),
        bcc=_recipients("Bcc addresses"),
        subject=_string("Subject line", minLength=1, maxLength=900),
        text=_string("Plain-text body", minLength=1),
        html=_string("Optional HTML body; the plain-text body is still sent" if send else "Optional HTML body"),
    )


def list_schema() -> Schema:
    return _object(
        [],
        folder={"type": "string", "enum": ["inbox", "archive", "spam", "sent", "trash"], "description": "Defaults to inbox"},
        query=_string('Search, for example: from:ada@example.com is:unread after:2026-09-01 "late fee"', maxLength=256),
        unread_only={"type": "boolean", "description": "Only threads with unread messages"},
        limit={"type": "integer", "minimum": 1, "maximum": 50, "description": "Threads per page, 10 by default"},
        after=_string("next_cursor from the previous page"),
    )


def get_schema() -> Schema:
    return _object(["thread_id"], thread_id=_string("The thread id from list_inbox_threads", minLength=1))


def reply_schema() -> Schema:
    return _object(
        ["thread_id", "text"],
        thread_id=_string("The thread to answer", minLength=1),
        email_id=_string("The message to answer, from get_thread. Defaults to the newest received message"),
        text=_string("Plain-text reply body", minLength=1),
        html=_string("Optional HTML reply body"),
    )


def validate(schema: Schema, args: dict[str, Any]) -> None:
    """Check inputs even when a framework passes raw model output through."""
    if not isinstance(args, dict):
        raise TypeError("Expected a JSON object")
    for key in schema["required"]:
        if key not in args:
            raise ValueError(f"Missing argument: {key}")
    for key, value in args.items():
        if key not in schema["properties"]:
            raise ValueError(f"Unexpected argument: {key}")
        _check(key, value, schema["properties"][key])


def _check(key: str, value: Any, field: Schema) -> None:
    kind = field["type"]
    if kind == "string":
        if not isinstance(value, str) or not field.get("minLength", 0) <= len(value) <= field.get("maxLength", len(value)):
            raise ValueError(f"Invalid string for {key}")
        if "enum" in field and value not in field["enum"]:
            raise ValueError(f"Invalid choice for {key}")
    elif kind == "array":
        if not isinstance(value, list) or not field.get("minItems", 0) <= len(value) <= field["maxItems"]:
            raise ValueError(f"Invalid list for {key}")
        for item in value:
            _check(key, item, field["items"])
    elif kind == "integer":
        if type(value) is not int or not field["minimum"] <= value <= field["maximum"]:
            raise ValueError(f"Invalid integer for {key}")
    elif kind == "boolean" and not isinstance(value, bool):
        raise ValueError(f"Invalid boolean for {key}")
