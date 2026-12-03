"""Synthetic Gmail API resources and a stateful fake Gmail server (respx).

All content is fictional. Message resources mirror ``users.messages.get(format=full)``.
"""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass, field
from typing import Any

import httpx
import respx

from tests.fakes.google import GMAIL_BASE


def b64(text: str, charset: str = "utf-8") -> str:
    return base64.urlsafe_b64encode(text.encode(charset)).decode().rstrip("=")


def part(
    mime: str, body: str | None = None, *, charset: str = "utf-8", **extra: Any
) -> dict[str, Any]:
    headers = [{"name": "Content-Type", "value": f"{mime}; charset={charset}"}]
    return {
        "mimeType": mime,
        "filename": "",
        "headers": headers,
        "body": {"size": len(body or ""), "data": b64(body, charset)}
        if body is not None
        else {"size": 0},
        **extra,
    }


def attachment(filename: str, mime: str = "application/pdf", size: int = 12345) -> dict[str, Any]:
    return {
        "mimeType": mime,
        "filename": filename,
        "headers": [{"name": "Content-Disposition", "value": f'attachment; filename="{filename}"'}],
        "body": {"size": size, "attachmentId": "ANGjdJ-fake"},
    }


def message(
    gmail_id: str,
    *,
    thread_id: str | None = None,
    subject: str = "Hello",
    sender: str = "Grace Hopper <grace@example.com>",
    to: str = "Ada Example <ada@example.com>",
    text: str | None = "Plain body",
    html: str | None = None,
    attachments: list[dict[str, Any]] | None = None,
    labels: list[str] | None = None,
    internal_ms: int = 1_790_000_000_000,
    history_id: int = 1000,
    extra_headers: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    headers = [
        {"name": "Subject", "value": subject},
        {"name": "From", "value": sender},
        {"name": "To", "value": to},
        {"name": "Message-ID", "value": f"<{gmail_id}@mail.example.com>"},
        *(extra_headers or []),
    ]
    body_parts: list[dict[str, Any]] = []
    if text is not None:
        body_parts.append(part("text/plain", text))
    if html is not None:
        body_parts.append(part("text/html", html))
    if len(body_parts) == 1 and not attachments:
        payload = {**body_parts[0], "headers": headers + body_parts[0]["headers"]}
    else:
        alternative = {
            "mimeType": "multipart/alternative",
            "filename": "",
            "headers": [],
            "body": {"size": 0},
            "parts": body_parts,
        }
        children = [alternative, *(attachments or [])]
        payload = {
            "mimeType": "multipart/mixed",
            "filename": "",
            "headers": headers,
            "body": {"size": 0},
            "parts": children,
        }
    return {
        "id": gmail_id,
        "threadId": thread_id or f"t-{gmail_id}",
        "labelIds": labels if labels is not None else ["INBOX", "UNREAD"],
        "snippet": (text or "")[:100],
        "historyId": str(history_id),
        "internalDate": str(internal_ms),
        "sizeEstimate": 2048,
        "payload": payload,
    }


@dataclass
class FakeGmail:
    """In-memory mailbox served over the Gmail REST API shape."""

    router: respx.MockRouter
    messages: dict[str, dict[str, Any]] = field(default_factory=dict)
    history_id: int = 1000
    history: list[dict[str, Any]] = field(default_factory=list)
    history_expired: bool = False
    page_size: int = 2
    calls: list[str] = field(default_factory=list)
    drafts: dict[str, httpx.Request] = field(default_factory=dict)
    fail_next: list[int] = field(default_factory=list)  # status codes to return first
    labels: list[dict[str, Any]] = field(
        default_factory=lambda: [{"id": "Label_1", "name": "Receipts", "type": "user"}]
    )
    modify_calls: list[dict[str, Any]] = field(default_factory=list)
    deny_modify: bool = False  # simulate a token without gmail.modify (403 insufficientPermissions)

    def _modify(self, request: httpx.Request) -> httpx.Response:
        """POST /messages/batchModify, /messages/{id}/trash, /messages/{id}/untrash."""
        import json as _json

        if not request.headers.get("authorization", "").startswith("Bearer ya29."):
            return httpx.Response(401, json={"error": {"code": 401}})
        if self.deny_modify:
            return httpx.Response(
                403,
                json={"error": {"code": 403, "errors": [{"reason": "insufficientPermissions"}]}},
            )
        path = request.url.path.split("/users/me", 1)[1]
        self.calls.append(f"POST {path}")
        if path == "/messages/batchModify":
            body = _json.loads(request.content)
            self.modify_calls.append(body)
            for gid in body["ids"]:
                if gid in self.messages:
                    self.relabel(gid, add=body["addLabelIds"], remove=body["removeLabelIds"])
            return httpx.Response(204)
        if match := re.fullmatch(r"/messages/([^/]+)/(trash|untrash)", path):
            gid, op = match.groups()
            if gid not in self.messages:
                return httpx.Response(404, json={"error": {"code": 404}})
            self.modify_calls.append({"op": op, "id": gid})
            if op == "trash":
                self.relabel(gid, add=["TRASH"], remove=["INBOX"])
            else:
                self.relabel(gid, add=["INBOX"], remove=["TRASH"])
            return httpx.Response(200, json=self.messages[gid])
        if path == "/labels":
            body = _json.loads(request.content)
            label = {"id": f"Label_{len(self.labels) + 1}", "name": body["name"], "type": "user"}
            self.labels.append(label)
            return httpx.Response(200, json=label)
        return httpx.Response(404)

    def add(self, msg: dict[str, Any], *, record_history: bool = True) -> None:
        self.history_id += 1
        msg["historyId"] = str(self.history_id)
        self.messages[msg["id"]] = msg
        if record_history:
            self.history.append(
                {
                    "id": str(self.history_id),
                    "messagesAdded": [{"message": {"id": msg["id"], "threadId": msg["threadId"]}}],
                }
            )

    def delete(self, gmail_id: str) -> None:
        self.history_id += 1
        msg = self.messages.pop(gmail_id)
        self.history.append(
            {
                "id": str(self.history_id),
                "messagesDeleted": [{"message": {"id": gmail_id, "threadId": msg["threadId"]}}],
            }
        )

    def relabel(self, gmail_id: str, *, add: list[str] = (), remove: list[str] = ()) -> None:  # type: ignore[assignment]
        self.history_id += 1
        msg = self.messages[gmail_id]
        msg["labelIds"] = [lab for lab in msg["labelIds"] if lab not in remove] + list(add)
        record: dict[str, Any] = {"id": str(self.history_id)}
        if add:
            record["labelsAdded"] = [
                {"message": {"id": gmail_id, "labelIds": msg["labelIds"]}, "labelIds": list(add)}
            ]
        if remove:
            record["labelsRemoved"] = [
                {"message": {"id": gmail_id, "labelIds": msg["labelIds"]}, "labelIds": list(remove)}
            ]
        self.history.append(record)

    # --- handlers ----------------------------------------------------------------------

    def _maybe_fail(self) -> httpx.Response | None:
        if self.fail_next:
            status = self.fail_next.pop(0)
            reason = "rateLimitExceeded" if status in (403, 429) else "backendError"
            return httpx.Response(
                status, json={"error": {"code": status, "errors": [{"reason": reason}]}}
            )
        return None

    def _handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.split("/users/me", 1)[1]
        self.calls.append(path)
        if failure := self._maybe_fail():
            return failure
        if not request.headers.get("authorization", "").startswith("Bearer ya29."):
            return httpx.Response(401, json={"error": {"code": 401}})
        if path == "/labels":
            return httpx.Response(200, json={"labels": self.labels})
        if path == "/profile":
            return httpx.Response(
                200, json={"emailAddress": "ada@example.com", "historyId": str(self.history_id)}
            )
        if path == "/messages":
            ids = sorted(
                self.messages, key=lambda i: int(self.messages[i]["internalDate"]), reverse=True
            )
            start = int(request.url.params.get("pageToken") or 0)
            page = ids[start : start + self.page_size]
            body: dict[str, Any] = {
                "messages": [{"id": i, "threadId": self.messages[i]["threadId"]} for i in page]
            }
            if start + self.page_size < len(ids):
                body["nextPageToken"] = str(start + self.page_size)
            return httpx.Response(200, json=body)
        if match := re.fullmatch(r"/messages/([^/]+)", path):
            msg = self.messages.get(match.group(1))
            if msg is None:
                return httpx.Response(
                    404, json={"error": {"code": 404, "errors": [{"reason": "notFound"}]}}
                )
            return httpx.Response(200, json=msg)
        if path == "/history":
            if self.history_expired:
                return httpx.Response(
                    404, json={"error": {"code": 404, "errors": [{"reason": "notFound"}]}}
                )
            start_id = int(request.url.params["startHistoryId"])
            records = [h for h in self.history if int(h["id"]) > start_id]
            return httpx.Response(200, json={"history": records, "historyId": str(self.history_id)})
        if match := re.fullmatch(r"/drafts/([^/]+)", path):
            if match.group(1) in self.drafts:
                return httpx.Response(200, json={"id": match.group(1)})
            return httpx.Response(404, json={"error": {"code": 404}})
        return httpx.Response(404)

    def _create_draft(self, request: httpx.Request) -> httpx.Response:
        if not request.headers.get("authorization", "").startswith("Bearer ya29."):
            return httpx.Response(401, json={"error": {"code": 401}})
        draft_id = f"r-draft-{len(self.drafts) + 1}"
        self.drafts[draft_id] = request
        return httpx.Response(
            200, json={"id": draft_id, "message": {"id": f"dm{len(self.drafts)}"}}
        )


def install_fake_gmail(router: respx.MockRouter) -> FakeGmail:
    fake = FakeGmail(router=router)
    router.get(url__startswith=f"{GMAIL_BASE}/users/me").mock(side_effect=fake._handle)
    router.post(f"{GMAIL_BASE}/users/me/drafts").mock(side_effect=fake._create_draft)
    router.post(url__startswith=f"{GMAIL_BASE}/users/me/messages").mock(side_effect=fake._modify)
    router.post(f"{GMAIL_BASE}/users/me/labels").mock(side_effect=fake._modify)
    return fake
