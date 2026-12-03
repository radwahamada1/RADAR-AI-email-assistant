"""Parse Gmail API ``users.messages.get(format=full)`` resources into a typed structure.

Gmail returns a MIME tree with base64url-encoded part bodies. This module decodes text parts
using the charset declared in each part's headers, prefers text/plain over HTML, converts HTML
to visible text, and records attachment metadata only (attachments are never downloaded).
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import html
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses
from typing import Any

from app.integrations.gmail.html_text import html_to_text, normalize_whitespace

MAX_DEPTH = 20
MAX_ATTACHMENTS = 50
MAX_HEADER_CHARS = 2000


@dataclass(frozen=True, slots=True)
class Address:
    name: str | None
    address: str

    def as_dict(self) -> dict[str, str | None]:
        return {"name": self.name, "address": self.address}


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    mime_type: str
    size: int

    def as_dict(self) -> dict[str, str | int]:
        return {"filename": self.filename, "mime_type": self.mime_type, "size": self.size}


@dataclass
class ParsedMessage:
    gmail_id: str
    thread_id: str
    label_ids: list[str]
    snippet: str
    internal_date: datetime
    history_id: int | None
    size_estimate: int | None
    subject: str | None
    sender: Address | None
    to: list[Address]
    cc: list[Address]
    rfc822_message_id: str | None
    list_unsubscribe: bool
    precedence: str | None
    auto_submitted: str | None
    text: str
    links: list[str]
    has_html: bool
    attachments: list[Attachment] = field(default_factory=list)

    @property
    def is_unread(self) -> bool:
        return "UNREAD" in self.label_ids

    @property
    def body_sha256(self) -> bytes:
        return hashlib.sha256(self.text.encode()).digest()

    @property
    def list_headers(self) -> dict[str, Any]:
        return {
            "list_unsubscribe": self.list_unsubscribe,
            "precedence": self.precedence,
            "auto_submitted": self.auto_submitted,
        }


def _decode_header_value(value: str) -> str:
    """Decode RFC 2047 encoded-words; never raise on malformed input."""
    try:
        decoded = str(make_header(decode_header(value)))
    except (UnicodeDecodeError, LookupError, ValueError, binascii.Error):
        decoded = value
    return " ".join(decoded.split())[:MAX_HEADER_CHARS]


def _headers(part: dict[str, Any]) -> dict[str, str]:
    """Lower-cased header map; first occurrence wins (matches how mail clients display)."""
    result: dict[str, str] = {}
    for header in part.get("headers") or []:
        name = str(header.get("name", "")).lower()
        if name and name not in result:
            result[name] = str(header.get("value", ""))
    return result


def _addresses(value: str | None) -> list[Address]:
    if not value:
        return []
    out: list[Address] = []
    for name, addr in getaddresses([value]):
        addr = addr.strip()
        if "@" not in addr:
            continue
        clean_name = _decode_header_value(name) if name else None
        out.append(Address(name=clean_name or None, address=addr[:320]))
    return out[:100]


def _charset(headers: dict[str, str]) -> str:
    msg = Message()
    msg["content-type"] = headers.get("content-type", "text/plain")
    return msg.get_content_charset() or "utf-8"


def _decode_body(data: str | None, charset: str) -> str:
    if not data:
        return ""
    try:
        raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
    except (binascii.Error, ValueError):
        return ""
    try:
        return raw.decode(charset, errors="replace")
    except LookupError:  # unknown charset label
        return raw.decode("utf-8", errors="replace")


def _is_attachment(part: dict[str, Any], headers: dict[str, str]) -> bool:
    disposition = headers.get("content-disposition", "").lower()
    return bool(part.get("filename")) or disposition.startswith("attachment")


def _walk(
    part: dict[str, Any],
    found: dict[str, str],
    attachments: list[Attachment],
    depth: int = 0,
) -> None:
    if depth > MAX_DEPTH:
        return
    mime = str(part.get("mimeType", "")).lower()
    headers = _headers(part)
    body = part.get("body") or {}

    if mime == "message/rfc822" or _is_attachment(part, headers):
        if len(attachments) < MAX_ATTACHMENTS:
            filename = _decode_header_value(str(part.get("filename") or "")) or "(unnamed)"
            attachments.append(
                Attachment(
                    filename=filename[:255], mime_type=mime[:127], size=int(body.get("size", 0))
                )
            )
        return  # never descend into attachments or forwarded messages' bodies

    if mime in ("text/plain", "text/html"):
        key = "plain" if mime == "text/plain" else "html"
        if key not in found:  # first matching part wins
            found[key] = _decode_body(body.get("data"), _charset(headers))
        return

    for child in part.get("parts") or []:
        _walk(child, found, attachments, depth + 1)


def parse_message(resource: dict[str, Any]) -> ParsedMessage:
    payload = resource.get("payload") or {}
    headers = _headers(payload)
    found: dict[str, str] = {}
    attachments: list[Attachment] = []
    _walk(payload, found, attachments)

    links: list[str] = []
    if found.get("plain", "").strip():
        text = normalize_whitespace(found["plain"])
        if "html" in found:
            links = html_to_text(found["html"]).links
    elif "html" in found:
        extracted = html_to_text(found["html"])
        text, links = extracted.text, extracted.links
    else:
        text = ""

    senders = _addresses(headers.get("from"))
    try:
        internal = datetime.fromtimestamp(int(resource.get("internalDate", 0)) / 1000, tz=UTC)
    except (TypeError, ValueError):
        internal = datetime.now(UTC)
    subject = headers.get("subject")
    history = resource.get("historyId")
    return ParsedMessage(
        gmail_id=str(resource["id"]),
        thread_id=str(resource.get("threadId") or resource["id"]),
        label_ids=[str(label) for label in resource.get("labelIds") or []],
        snippet=html.unescape(str(resource.get("snippet") or ""))[:500],
        internal_date=internal,
        history_id=int(history) if history is not None else None,
        size_estimate=resource.get("sizeEstimate"),
        subject=_decode_header_value(subject) if subject is not None else None,
        sender=senders[0] if senders else None,
        to=_addresses(headers.get("to")),
        cc=_addresses(headers.get("cc")),
        rfc822_message_id=(headers.get("message-id") or None),
        list_unsubscribe="list-unsubscribe" in headers,
        precedence=(headers.get("precedence") or "").lower()[:32] or None,
        auto_submitted=(headers.get("auto-submitted") or "").lower()[:64] or None,
        text=text,
        links=links,
        has_html="html" in found,
        attachments=attachments,
    )
