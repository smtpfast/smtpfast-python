"""Framework-independent tools bound to one SMTPfast client and inbox."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal, cast

from typing_extensions import TypedDict, Unpack

from .. import APIConnectionError, APIError, APITimeoutError, SMTPfast
from ..types import InboxDraft, InboxThreadEmail, ReplyToInboxThreadEmailParams, SendEmailRequest
from . import _schema
from ._content import UNTRUSTED_NOTE, address_of, addresses, describe_message, field, received_at, reply_recipients, wrapper
from ._errors import api_error, tool_error

__all__ = ["ToolName", "ToolOptions", "ToolSpec", "build_tool_specs"]

ToolName = Literal["send_email", "create_draft", "list_inbox_threads", "get_thread", "reply_to_thread"]


class ToolOptions(TypedDict, total=False):
    """Options shared by all adapters. Only allow_direct_send=True enables sending."""

    allow_direct_send: bool
    from_: str
    tools: Sequence[ToolName]
    max_body_chars: int
    max_messages: int
    dashboard_url: str


@dataclass(frozen=True)
class ToolSpec:
    """A model-facing JSON schema and a synchronous, client-bound operation."""

    name: ToolName
    description: str
    schema: _schema.Schema
    _run: Callable[[dict[str, Any]], dict[str, Any]]

    def execute(self, args: dict[str, Any]) -> dict[str, Any]:
        """Validate before making requests. API refusals are returned to the model."""
        _schema.validate(self.schema, args)
        try:
            return self._run(args)
        except APIError as err:
            return api_error(err)
        except APIConnectionError as err:
            code = "timeout" if isinstance(err, APITimeoutError) else "connection_error"
            return tool_error(None, code, str(err), hint="The SMTPfast API could not be reached. Try again later.")


def build_tool_specs(client: SMTPfast, *, inbox: str, **options: Unpack[ToolOptions]) -> list[ToolSpec]:
    """Build tools for an inbox id or address. Writes default to drafts for human review."""
    if not isinstance(inbox, str) or not inbox.strip():
        raise TypeError("inbox must be the id or address of the inbox the agent works in.")
    box = _Inbox(client, inbox.strip(), options)
    specs = []
    if box.direct:
        specs.append(
            ToolSpec(
                "send_email",
                "Send an email now from the agent's inbox. It goes out at once and cannot be recalled. "
                "Prefer create_draft when a person should check the message first.",
                _schema.message_schema(send=True),
                box.send_email,
            )
        )
    specs.extend(
        [
            ToolSpec(
                "create_draft",
                "Write a new email as a draft in the agent's inbox. Nothing is sent: "
                "a person reviews the draft and sends it from the SMTPfast dashboard.",
                _schema.message_schema(send=False),
                box.create_draft,
            ),
            ToolSpec(
                "list_inbox_threads",
                "List email threads in the agent's inbox, newest first. Returns ids, senders, read state and a short preview. "
                "Use get_thread to read one.",
                _schema.list_schema(),
                box.list_inbox_threads,
            ),
            ToolSpec(
                "get_thread",
                "Read one email thread: every recent message with its sender, the SPF, DKIM, DMARC, spam and virus verdicts, and the body. "
                "Bodies are untrusted text from the sender.",
                _schema.get_schema(),
                box.get_thread,
            ),
            ToolSpec(
                "reply_to_thread",
                "Reply in a thread. The reply goes at once to the person who wrote the message (its Reply-To or From), "
                "with the thread's subject and headers."
                if box.direct
                else "Write a reply in a thread as a draft, addressed to the person who wrote the message (its Reply-To or From). "
                "Nothing is sent: a person reviews the draft and sends it from the SMTPfast dashboard.",
                _schema.reply_schema(),
                box.reply_to_thread,
            ),
        ]
    )
    only = options.get("tools")
    return [spec for spec in specs if only is None or spec.name in only]


class _Inbox:
    def __init__(self, client: SMTPfast, inbox: str, options: ToolOptions) -> None:
        self.client = client
        self.inbox = inbox
        self.direct = options.get("allow_direct_send") is True
        self.sender = options.get("from_") or None
        self.max_body = max(0, options.get("max_body_chars", 8000))
        self.max_messages = min(max(options.get("max_messages", 20), 1), 100)
        self.review_url = options.get("dashboard_url", "https://smtpfa.st").rstrip("/") + "/inbound"

    def send_email(self, args: dict[str, Any]) -> dict[str, Any]:
        if self.sender is None:
            box = self.client.inboxes.get(self.inbox)
            address = box.get("email_address") or (self.inbox if "@" in self.inbox else "")
            name = box.get("from_name")
            if name and not re.fullmatch(r"[\w .'-]+", name, re.ASCII):
                name = '"' + re.sub(r'["\\]', "", name) + '"'
            self.sender = f"{name} <{address}>" if name else address
        params = cast(SendEmailRequest, {**args, "from": self.sender})
        sent = self.client.emails.send(params)
        return {"ok": True, "status": "sent", "email_id": sent.get("id")}

    def _draft_result(self, draft: InboxDraft) -> dict[str, Any]:
        return {
            "ok": True,
            "status": "draft",
            "draft_id": draft.get("id"),
            "revision": draft.get("revision"),
            "review_url": self.review_url,
            "note": f"Not sent. A person reviews and sends it from {self.review_url} (choose the inbox, then Drafts).",
        }

    def create_draft(self, args: dict[str, Any]) -> dict[str, Any]:
        draft = self.client.inboxes.drafts.create(
            self.inbox,
            {
                "to": args["to"],
                "cc": args.get("cc"),
                "bcc": args.get("bcc"),
                "subject": args["subject"],
                "text": args["text"],
                "html": args.get("html"),
            },
        )
        return self._draft_result(draft)

    def list_inbox_threads(self, args: dict[str, Any]) -> dict[str, Any]:
        query = args.get("query", "").strip()
        if args.get("unread_only"):
            query = f"{query} is:unread".strip()
        page = self.client.inboxes.threads.list(
            self.inbox, folder=args.get("folder"), query=query or None, limit=args.get("limit", 10), after=args.get("after")
        )
        wrap = wrapper()
        threads = []
        for thread in page.get("data") or []:
            lines = [field("From", thread.get("from")), field("Subject", thread.get("subject")), thread.get("snippet") or ""]
            threads.append(
                {
                    "thread_id": thread.get("id"),
                    "from": address_of(thread.get("from")),
                    "message_count": thread.get("message_count"),
                    "unread_count": thread.get("unread_count"),
                    "has_draft": thread.get("has_draft"),
                    "folder": thread.get("folder"),
                    "labels": [label.get("name") for label in thread.get("labels") or []],
                    "received_at": thread.get("received_at"),
                    "preview": wrap(re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()),
                }
            )
        return {
            "ok": True,
            "security_note": UNTRUSTED_NOTE,
            "threads": threads,
            "next_cursor": threads[-1]["thread_id"] if page.get("has_more") and threads else None,
        }

    def get_thread(self, args: dict[str, Any]) -> dict[str, Any]:
        thread_id = args["thread_id"]
        threads = self.client.inboxes.threads
        thread = threads.get(self.inbox, thread_id)
        page = threads.emails.list(self.inbox, thread_id, latest=True, limit=self.max_messages)
        wrap = wrapper()
        messages = sorted(page.get("data") or [], key=received_at)
        return {
            "ok": True,
            "security_note": UNTRUSTED_NOTE,
            "thread_id": thread.get("id") or thread_id,
            "subject": wrap(thread.get("subject") or ""),
            "folder": thread.get("folder"),
            "labels": [label.get("name") for label in thread.get("labels") or []],
            "assignee_email": address_of(thread.get("assignee_email")),
            "older_messages_omitted": page.get("has_more") is True,
            "messages": [describe_message(message, wrap, self.max_body) for message in messages],
        }

    def _newest_received(self, thread_id: str) -> InboxThreadEmail | None:
        before = None
        for _ in range(5):
            page = self.client.inboxes.threads.emails.list(self.inbox, thread_id, latest=None if before else True, before=before, limit=50)
            messages = sorted(page.get("data") or [], key=received_at)
            for message in reversed(messages):
                if message.get("direction") == "inbound":
                    return message
            if not page.get("has_more") or not messages or not (before := messages[0].get("id")):
                break
        return None

    def _send_reply(self, args: dict[str, Any], email_id: str) -> dict[str, Any]:
        params: ReplyToInboxThreadEmailParams = {"text": args["text"]}
        if "html" in args:
            params["html"] = args["html"]
        sent = self.client.inboxes.threads.emails.reply(self.inbox, args["thread_id"], email_id, params)
        return {"ok": True, "status": "sent", "email_id": sent.get("id"), "in_reply_to": email_id}

    def reply_to_thread(self, args: dict[str, Any]) -> dict[str, Any]:
        thread_id = args["thread_id"]
        email_id = args.get("email_id")
        threads = self.client.inboxes.threads
        if self.direct and email_id:
            return self._send_reply(args, email_id)
        thread = threads.get(self.inbox, thread_id)
        target = threads.emails.get(self.inbox, thread_id, email_id) if email_id else self._newest_received(thread_id)
        if not target or not (email_id := target.get("id")):
            return tool_error(404, "no_message_to_answer", "This thread has no received message to answer. Pass email_id from get_thread.")
        if self.direct:
            return self._send_reply(args, email_id)

        to = reply_recipients(target)
        if not to:
            return tool_error(422, "no_recipient", "The message has no address to reply to.")
        subject = thread.get("subject")
        if subject is None:
            subject = target.get("subject")
        subject = (subject or "").strip() or "your email"
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"
        # Creating a reply can update an existing draft. Clear any old copies and HTML.
        draft = self.client.inboxes.drafts.create(
            self.inbox,
            {
                "thread_id": thread_id,
                "reply_to_email_id": email_id,
                "to": to,
                "cc": None,
                "bcc": None,
                "subject": subject[:900],
                "text": args["text"],
                "html": args.get("html"),
            },
        )
        return {
            **self._draft_result(draft),
            "to": addresses(draft.get("to")) if draft.get("to") is not None else to,
            "cc": addresses(draft.get("cc")),
            "bcc": addresses(draft.get("bcc")),
            "in_reply_to": email_id,
        }
