"""Text preprocessing shared by training and inference (one implementation → no skew).

``tokens(email)`` is passed as the ``analyzer`` to scikit-learn's TfidfVectorizer during
training and called directly by the pure-Python inference code, so both see identical features.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise

MAX_BODY_CHARS = 3000

_URL = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_AMOUNT = re.compile(
    r"(?:[$€£]\s?\d[\d,.]*|\d[\d,.]*\s?(?:usd|eur|gbp|dollars|euros))", re.IGNORECASE
)
_NUMBER = re.compile(r"\d+")
_WORD = re.compile(r"[a-z][a-z']+")
_QUOTE_HEADER = re.compile(r"^on .{0,200} wrote:\s*$", re.IGNORECASE | re.MULTILINE)
_NOREPLY = re.compile(
    r"no-?reply|notifications?|mailer|newsletter|news@|deals|info@", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class EmailInput:
    subject: str
    body: str
    sender_address: str = ""
    sender_name: str = ""
    list_unsubscribe: bool = False
    precedence: str | None = None
    auto_submitted: str | None = None


def strip_quoted(body: str) -> str:
    """Drop quoted replies (lines starting with '>' and everything after 'On … wrote:')."""
    match = _QUOTE_HEADER.search(body)
    if match:
        body = body[: match.start()]
    return "\n".join(line for line in body.splitlines() if not line.lstrip().startswith(">"))


def normalize(text: str) -> str:
    text = text.lower()
    text = _URL.sub(" urltoken ", text)
    text = _EMAIL.sub(" emailtoken ", text)
    text = _AMOUNT.sub(" amounttoken ", text)
    return _NUMBER.sub(" numtoken ", text)


def _words(text: str) -> list[str]:
    return _WORD.findall(normalize(text))


def tokens(email: EmailInput) -> list[str]:
    """Feature tokens: subject unigrams (prefixed), body unigrams + bigrams, header flags."""
    subject = _words(email.subject)
    body = _words(strip_quoted(email.body)[:MAX_BODY_CHARS])
    out = [f"s:{w}" for w in subject]
    out += subject + body
    out += [f"{a}_{b}" for a, b in pairwise(body)]
    if email.list_unsubscribe:
        out.append("__list_unsubscribe__")
    if (email.precedence or "").lower() in {"bulk", "list", "junk"}:
        out.append("__bulk__")
    if (email.auto_submitted or "").lower() not in {"", "no"}:
        out.append("__auto_submitted__")
    if _NOREPLY.search(email.sender_address):
        out.append("__automated_sender__")
    if email.sender_name and not _NOREPLY.search(email.sender_address):
        out.append("__named_sender__")
    return out
