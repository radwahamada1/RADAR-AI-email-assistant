"""Convert email HTML to plain text for classification and analysis.

Uses the standard-library HTML parser (lenient with malformed markup, never fetches anything).
Removes content a human reader would not see: scripts, styles, head, and elements hidden with
``display:none`` / ``visibility:hidden`` / zero font size / ``hidden``. Hidden text is a common
vector for prompt injection and for marketing "preheader" noise, so it must not reach the LLM.
Links are collected separately (http/https only); images are ignored (tracking pixels).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_INPUT_CHARS = 2_000_000
MAX_OUTPUT_CHARS = 100_000
MAX_LINKS = 200

_SKIP_TAGS = {"script", "style", "head", "title", "noscript", "template", "svg", "object", "iframe"}
_VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source",
    "track", "wbr",
}  # fmt: skip
_BLOCK_TAGS = {
    "p", "div", "section", "article", "header", "footer", "table", "tr", "ul", "ol", "li",
    "blockquote", "pre", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "br", "dl", "dt", "dd",
    "address", "center", "form", "fieldset", "figure", "figcaption", "main", "nav", "aside",
}  # fmt: skip
_SPACES = re.compile("[ \\t\\u00a0\\u200b\\u200c\\u200d\\ufeff]+")
_HIDDEN_STYLE = re.compile(
    r"display\s*:\s*none|visibility\s*:\s*hidden|font-size\s*:\s*0(?![.\d]*[1-9])|"
    r"max-height\s*:\s*0(?![.\d]*[1-9])|opacity\s*:\s*0(?![.\d]*[1-9])",
    re.IGNORECASE,
)


@dataclass
class ExtractedText:
    text: str
    links: list[str] = field(default_factory=list)


class _Extractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.links: list[str] = []
        # Stack of (tag, suppresses_text) for open non-void elements.
        self._stack: list[tuple[str, bool]] = []
        self._suppressed = 0
        self._chars = 0

    def _is_hidden(self, tag: str, attrs: list[tuple[str, str | None]]) -> bool:
        if tag in _SKIP_TAGS:
            return True
        attr = {k.lower(): (v or "") for k, v in attrs}
        if "hidden" in attr or attr.get("aria-hidden", "").lower() == "true":
            return True
        return bool(_HIDDEN_STYLE.search(attr.get("style", "")))

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        hidden = self._is_hidden(tag, attrs)
        if tag not in _VOID_TAGS:
            self._stack.append((tag, hidden))
            if hidden:
                self._suppressed += 1
        if self._suppressed:
            return
        if tag in _BLOCK_TAGS:
            self.parts.append("\n")
        if tag == "li":
            self.parts.append("- ")
        if tag == "a" and len(self.links) < MAX_LINKS:
            href = dict(attrs).get("href") or ""
            if href.lower().startswith(("http://", "https://")):
                self.links.append(href.strip()[:2048])

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self._suppressed and tag.lower() in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _VOID_TAGS:
            return
        # Pop to the matching open tag (tolerates unclosed children in malformed HTML).
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index][0] == tag:
                for _, hidden in self._stack[index:]:
                    if hidden:
                        self._suppressed -= 1
                del self._stack[index:]
                break
        if not self._suppressed and tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._suppressed or self._chars > MAX_OUTPUT_CHARS:
            return
        self.parts.append(data)
        self._chars += len(data)


def normalize_whitespace(text: str) -> str:
    lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
    out = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    return out[:MAX_OUTPUT_CHARS]


def html_to_text(html: str) -> ExtractedText:
    parser = _Extractor()
    try:
        parser.feed(html[:MAX_INPUT_CHARS])
        parser.close()
    except (AssertionError, ValueError):  # pragma: no cover — HTMLParser is very lenient
        pass
    return ExtractedText(text=normalize_whitespace("".join(parser.parts)), links=parser.links)
