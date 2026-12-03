"""Fake Google (OAuth consent + token endpoint + Gmail API) for LOCAL DEVELOPMENT ONLY.

Lets you run the full RADAR stack (extension → backend → worker → "Gmail") without a Google
Cloud project or a real mailbox. The mailbox is synthetic: fictional people and companies on
example.com / .test domains.

    python3 scripts/dev/fake_google.py --port 9999

Then start the backend with (development only; production rejects non-https Google URLs):

    RADAR_GOOGLE_AUTH_URL=http://127.0.0.1:9999/o/oauth2/v2/auth
    RADAR_GOOGLE_TOKEN_URL=http://127.0.0.1:9999/token
    RADAR_GOOGLE_REVOKE_URL=http://127.0.0.1:9999/revoke
    RADAR_GMAIL_API_BASE=http://127.0.0.1:9999/gmail/v1
    RADAR_GOOGLE_CLIENT_ID=dev-client  RADAR_GOOGLE_CLIENT_SECRET=dev-secret
    RADAR_GOOGLE_REDIRECT_URIS=https://<your-extension-id>.chromiumapp.org/

The consent page approves immediately. POST /_admin/new-message adds an email (to test
incremental sync).
"""

# ruff: noqa: E501 — long synthetic sample strings; dev-only script

from __future__ import annotations

import argparse
import base64
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

CLIENT_ID = "dev-client"
GMAIL_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
NOW_MS = int(time.time() * 1000)

SAMPLES = [
    (
        "Priya Raman <priya@talent.northwind.test>",
        "Interview invitation: Backend Engineer",
        "Hi Ada, we'd like to invite you to a 45-minute technical interview. Are you available Thursday at 2pm or Friday at 10am? Please reply by Wednesday.",
    ),
    (
        "Billing <billing@cloudhost.example.com>",
        "Invoice #4821 is due on Dec 5",
        "Your invoice of $42.00 for November is due on December 5. Pay online in your dashboard.",
    ),
    (
        "The Weekly Byte <news@weeklybyte.example.com>",
        "This week in AI: 5 things to know",
        "Our editors picked the five stories you shouldn't miss this week. Unsubscribe any time.",
    ),
    (
        "Mum <mum@family.example.com>",
        "Sunday lunch?",
        "Are you coming on Sunday? Dad is making lasagne. Let me know by Friday!",
    ),
    (
        "Contoso Air <noreply@contoso-air.test>",
        "Your flight to Lisbon: check-in open",
        "Check-in is now open for flight CA 214 on Dec 12, departing 08:35. Boarding pass attached.",
    ),
    (
        "Greenhouse <no-reply@ats.example.com>",
        "Thanks for applying to Fabrikam",
        "We received your application for Data Analyst at Fabrikam. We'll be in touch.",
    ),
    (
        "Security <security@accounts.example.com>",
        "New sign-in to your account",
        "We noticed a new sign-in from Chrome on Linux. If this was you, no action is needed.",
    ),
    (
        "Shop Deals <deals@megastore.example.com>",
        "48h only: 30% off everything",
        "Black week starts now. Use code SAVE30 at checkout.",
    ),
    (
        "Conference Team <hello@devconf.test>",
        "Your DevConf ticket",
        "You're registered for DevConf on Jan 18. Doors open at 9:00.",
    ),
    (
        "Support <support@helpdesk.example.com>",
        "Ticket #77120 updated",
        "Our agent replied to your request about a missing refund.",
    ),
]


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


class Mailbox:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.history_id = 5000
        self.messages: dict[str, dict[str, Any]] = {}
        self.history: list[dict[str, Any]] = []
        for i, (sender, subject, body) in enumerate(SAMPLES):
            self.add(sender, subject, body, NOW_MS - (len(SAMPLES) - i) * 3_600_000, record=False)

    def add(
        self, sender: str, subject: str, body: str, internal_ms: int, record: bool = True
    ) -> str:
        with self.lock:
            self.history_id += 1
            gid = f"dev{self.history_id:x}"
            self.messages[gid] = {
                "id": gid,
                "threadId": f"t-{gid}",
                "labelIds": ["INBOX", "UNREAD"],
                "snippet": body[:120],
                "historyId": str(self.history_id),
                "internalDate": str(internal_ms),
                "sizeEstimate": len(body) + 500,
                "payload": {
                    "mimeType": "text/plain",
                    "filename": "",
                    "headers": [
                        {"name": "From", "value": sender},
                        {"name": "To", "value": "Ada Example <ada@example.com>"},
                        {"name": "Subject", "value": subject},
                        {"name": "Content-Type", "value": "text/plain; charset=utf-8"},
                        {"name": "Message-ID", "value": f"<{gid}@dev.example.com>"},
                    ],
                    "body": {"size": len(body), "data": b64(body)},
                },
            }
            if record:
                self.history.append(
                    {
                        "id": str(self.history_id),
                        "messagesAdded": [{"message": {"id": gid, "threadId": f"t-{gid}"}}],
                    }
                )
            return gid


MAILBOX = Mailbox()


def id_token() -> str:
    header = b64(json.dumps({"alg": "none"}))
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "sub": "dev-user-0001",
        "email": "ada@example.com",
        "email_verified": True,
        "name": "Ada Example (dev)",
        "exp": int(time.time()) + 3600,
    }
    return f"{header}.{b64(json.dumps(claims))}.{b64('dev-signature')}"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: Any) -> None:  # quieter default logging
        print(f"[fake-google] {self.command} {self.path.split('?')[0]}")

    def _json(self, status: int, data: Any) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _form(self) -> dict[str, str]:
        length = int(self.headers.get("Content-Length", "0"))
        return {k: v[0] for k, v in parse_qs(self.rfile.read(length).decode()).items()}

    def do_GET(self) -> None:
        url = urlparse(self.path)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/o/oauth2/v2/auth":
            target = f"{query['redirect_uri']}?{urlencode({'code': 'dev-code', 'state': query.get('state', '')})}"
            self.send_response(302)
            self.send_header("Location", target)
            self.end_headers()
            return
        if not self.headers.get("Authorization", "").startswith("Bearer ya29.dev"):
            return self._json(401, {"error": {"code": 401}})
        path = url.path.removeprefix("/gmail/v1/users/me")
        with MAILBOX.lock:
            if path == "/profile":
                return self._json(
                    200, {"emailAddress": "ada@example.com", "historyId": str(MAILBOX.history_id)}
                )
            if path == "/messages":
                ids = sorted(
                    MAILBOX.messages,
                    key=lambda i: int(MAILBOX.messages[i]["internalDate"]),
                    reverse=True,
                )
                start = int(query.get("pageToken", 0))
                size = int(query.get("maxResults", 100))
                body: dict[str, Any] = {
                    "messages": [
                        {"id": i, "threadId": MAILBOX.messages[i]["threadId"]}
                        for i in ids[start : start + size]
                    ]
                }
                if start + size < len(ids):
                    body["nextPageToken"] = str(start + size)
                return self._json(200, body)
            if path.startswith("/messages/"):
                msg = MAILBOX.messages.get(path.removeprefix("/messages/"))
                return self._json(200, msg) if msg else self._json(404, {"error": {"code": 404}})
            if path == "/history":
                start_id = int(query["startHistoryId"])
                records = [h for h in MAILBOX.history if int(h["id"]) > start_id]
                return self._json(200, {"history": records, "historyId": str(MAILBOX.history_id)})
        self._json(404, {"error": {"code": 404}})

    def do_POST(self) -> None:
        if self.path == "/token":
            form = self._form()
            if form.get("client_id") != CLIENT_ID:
                return self._json(401, {"error": "invalid_client"})
            if form.get("grant_type") == "authorization_code":
                return self._json(
                    200,
                    {
                        "access_token": f"ya29.dev-{int(time.time())}",
                        "refresh_token": "1//dev-refresh-token",
                        "expires_in": 3599,
                        "scope": f"openid email profile {GMAIL_SCOPE}",
                        "token_type": "Bearer",
                        "id_token": id_token(),
                    },
                )
            return self._json(
                200,
                {
                    "access_token": f"ya29.dev-{int(time.time())}",
                    "expires_in": 3599,
                    "scope": GMAIL_SCOPE,
                    "token_type": "Bearer",
                },
            )
        if self.path == "/revoke":
            self._form()
            return self._json(200, {})
        if self.path == "/_admin/new-message":
            gid = MAILBOX.add(
                "Priya Raman <priya@talent.northwind.test>",
                "Re: Interview invitation",
                "Great, Thursday 2pm is confirmed. See you then!",
                int(time.time() * 1000),
            )
            return self._json(200, {"id": gid})
        self._json(404, {})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=9999)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(
        f"[fake-google] listening on http://127.0.0.1:{args.port} with {len(MAILBOX.messages)} synthetic emails"
    )
    server.serve_forever()


if __name__ == "__main__":
    main()
