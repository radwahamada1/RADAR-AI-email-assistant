"""LLM gateway: the only module that talks to an LLM provider.

``LLMGateway`` is a small protocol so services and tests don't depend on the provider SDK.
``AnthropicGateway`` uses the official ``anthropic`` SDK:
- email analysis via ``beta.messages.parse`` with a Pydantic ``output_format`` (structured output);
- the assistant via ``beta.messages.create`` with strict tool schemas (agent loop in ai/agent.py).
Both enable server-side refusal fallbacks (``fallbacks="default"``) and check ``stop_reason``.
``OpenAICompatibleGateway`` (provider "groq") calls an OpenAI-compatible chat-completions
endpoint with httpx and translates to/from the Anthropic-shaped turns the agent loop uses, so
the agent, tools, grounding and approvals are provider-independent.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from app.ai.schemas import EmailAnalysis
from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger("radar.llm")

PROMPTS = Path(__file__).resolve().parent / "prompts"
ANALYZE_PROMPT_VERSION = "analyze_email.v1"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_EMAIL_CHARS = 12_000


class LLMError(Exception):
    """Provider unavailable, refused, or returned unusable output."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class AnalysisRequest:
    subject: str
    sender: str
    received: str
    body: str
    labels: list[str]


@dataclass(frozen=True)
class AnalysisResult:
    analysis: EmailAnalysis
    model: str
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ChatTurn:
    """One assistant model response in the agent loop."""

    content: list[dict[str, Any]]  # assistant content blocks (text / tool_use) as plain dicts
    stop_reason: str
    input_tokens: int
    output_tokens: int


class LLMGateway(Protocol):
    model: str

    async def analyze_email(self, request: AnalysisRequest) -> AnalysisResult: ...

    async def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatTurn: ...


@lru_cache(maxsize=8)
def load_prompt(name: str) -> str:
    return (PROMPTS / f"{name}.md").read_text(encoding="utf-8")


def wrap_untrusted(text: str, tag: str = "untrusted_email") -> str:
    """Escape so the content cannot close or forge the wrapper tag."""
    return f"<{tag}>\n{html.escape(text, quote=False)}\n</{tag}>"


def render_email(req: AnalysisRequest) -> str:
    body = req.body[:MAX_EMAIL_CHARS]
    meta = f"Subject: {req.subject}\nFrom: {req.sender}\nReceived: {req.received}\n\n{body}"
    labels = ", ".join(req.labels) or "none"
    return (
        f"RADAR's classifier labels (may be wrong): {labels}\n\n"
        f"{wrap_untrusted(meta)}\n\nAnalyse the email above."
    )


class AnthropicGateway:
    def __init__(self, settings: Settings) -> None:
        import anthropic  # imported lazily: the app runs without the AI features configured

        assert settings.anthropic_api_key is not None
        self._anthropic = anthropic
        self._client = anthropic.AsyncAnthropic(
            api_key=settings.anthropic_api_key.get_secret_value(), timeout=60.0, max_retries=2
        )
        self.model = settings.llm_model
        self._effort = settings.llm_effort

    async def analyze_email(self, request: AnalysisRequest) -> AnalysisResult:
        a = self._anthropic
        try:
            params: dict[str, Any] = {
                "model": self.model,
                "max_tokens": 4000,
                "system": [
                    {
                        "type": "text",
                        "text": load_prompt(ANALYZE_PROMPT_VERSION),
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                "messages": [{"role": "user", "content": render_email(request)}],
                "output_format": EmailAnalysis,
                "output_config": {"effort": self._effort},
                "betas": [FALLBACK_BETA],
                "fallbacks": "default",
            }
            response = await self._client.beta.messages.parse(**params)
        except (a.APIConnectionError, a.RateLimitError, a.InternalServerError) as exc:
            raise LLMError("llm_unavailable") from exc
        except a.APIStatusError as exc:
            log.warning("llm_api_error", status=exc.status_code)
            raise LLMError("llm_error") from exc
        if response.stop_reason == "refusal":
            raise LLMError("llm_refused")
        if response.stop_reason == "max_tokens" or response.parsed_output is None:
            raise LLMError("llm_invalid_output")
        return AnalysisResult(
            analysis=response.parsed_output,
            model=str(response.model),
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )

    async def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatTurn:
        a = self._anthropic
        try:
            params: dict[str, Any] = {
                "model": self.model,
                "max_tokens": 8000,
                "system": [
                    {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                ],
                "messages": messages,
                "tools": tools,
                "output_config": {"effort": self._effort},
                "betas": [FALLBACK_BETA],
                "fallbacks": "default",
            }
            response = await self._client.beta.messages.create(**params)
        except (a.APIConnectionError, a.RateLimitError, a.InternalServerError) as exc:
            raise LLMError("llm_unavailable") from exc
        except a.APIStatusError as exc:
            log.warning("llm_api_error", status=exc.status_code)
            raise LLMError("llm_error") from exc
        content = [
            block.model_dump(exclude_none=True)
            for block in response.content
            if block.type in ("text", "tool_use")
        ]
        return ChatTurn(
            content=content,
            stop_reason=str(response.stop_reason),
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
        )


# --- OpenAI-compatible providers (Groq) ---------------------------------------------------------

_STOP_REASONS = {"tool_calls": "tool_use", "stop": "end_turn", "length": "max_tokens"}
_JSON_INSTRUCTIONS = (
    "\n\n## Output format\nReply with ONE JSON object and nothing else (no markdown, no prose). "
    "It must validate against this JSON Schema; use null where the schema allows it instead of "
    "guessing:\n"
)


def tools_to_openai(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Anthropic tool definitions → OpenAI ``tools`` (same JSON Schema for the arguments)."""
    return [
        {
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t.get("description", ""),
                "parameters": t["input_schema"],
            },
        }
        for t in tools
    ]


def _text(blocks: list[dict[str, Any]]) -> str:
    return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text").strip()


def messages_to_openai(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Anthropic-shaped conversation (as built by ai/agent.py) → OpenAI chat messages.

    assistant ``tool_use`` blocks become ``tool_calls``; user ``tool_result`` blocks become
    ``role: tool`` messages tied to the call id.
    """
    out: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            calls = [
                {
                    "id": str(b["id"]),
                    "type": "function",
                    "function": {
                        "name": str(b["name"]),
                        "arguments": json.dumps(b.get("input") or {}),
                    },
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            msg: dict[str, Any] = {"role": "assistant", "content": _text(content) or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        for b in content:
            if b.get("type") == "tool_result":
                out.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(b.get("tool_use_id")),
                        "content": str(b.get("content", "")),
                    }
                )
        if text := _text(content):
            out.append({"role": "user", "content": text})
    return out


def turn_from_openai(data: dict[str, Any]) -> ChatTurn:
    """OpenAI chat-completion response → the Anthropic-shaped ``ChatTurn`` the agent expects."""
    choices = data.get("choices") or []
    if not choices:
        raise LLMError("llm_invalid_output")
    choice = choices[0]
    message = choice.get("message") or {}
    content: list[dict[str, Any]] = []
    if message.get("content"):
        content.append({"type": "text", "text": str(message["content"])})
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}  # the tool then rejects the call and the model sees the error
        content.append(
            {
                "type": "tool_use",
                "id": str(call.get("id")),
                "name": str(fn.get("name")),
                "input": args if isinstance(args, dict) else {},
            }
        )
    has_calls = any(b["type"] == "tool_use" for b in content)
    stop = (
        "tool_use" if has_calls else _STOP_REASONS.get(str(choice.get("finish_reason")), "end_turn")
    )
    usage = data.get("usage") or {}
    return ChatTurn(
        content=content,
        stop_reason=stop,
        input_tokens=int(usage.get("prompt_tokens") or 0),
        output_tokens=int(usage.get("completion_tokens") or 0),
    )


class OpenAICompatibleGateway:
    """Groq (or any OpenAI-compatible chat-completions API). No extra SDK: plain httpx."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        http: httpx.AsyncClient | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        self.model = model
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
        self._http = http or httpx.AsyncClient(timeout=timeout_s)

    async def _complete(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http.post(
                self._url, json={"model": self.model, **payload}, headers=self._headers
            )
        except httpx.HTTPError as exc:
            raise LLMError("llm_unavailable") from exc
        if response.status_code == 429 or response.status_code >= 500:
            # Rate limit (free tiers are tight) or provider outage: transient, jobs retry.
            log.warning("llm_api_error", status=response.status_code, provider="openai_compatible")
            raise LLMError("llm_unavailable")
        if response.status_code != 200:
            log.warning("llm_api_error", status=response.status_code, provider="openai_compatible")
            raise LLMError("llm_error")
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("llm_invalid_output") from exc
        if not isinstance(data, dict):
            raise LLMError("llm_invalid_output")
        return data

    async def analyze_email(self, request: AnalysisRequest) -> AnalysisResult:
        schema = json.dumps(EmailAnalysis.model_json_schema(), separators=(",", ":"))
        data = await self._complete(
            {
                "messages": [
                    {
                        "role": "system",
                        "content": load_prompt(ANALYZE_PROMPT_VERSION)
                        + _JSON_INSTRUCTIONS
                        + schema,
                    },
                    {"role": "user", "content": render_email(request)},
                ],
                "response_format": {"type": "json_object"},
                "temperature": 0,
                "max_tokens": 4000,
            }
        )
        choice = (data.get("choices") or [{}])[0]
        if choice.get("finish_reason") == "length":
            raise LLMError("llm_invalid_output")
        text = str((choice.get("message") or {}).get("content") or "")
        try:
            analysis = EmailAnalysis.model_validate_json(text)
        except ValidationError as exc:
            # Never store unvalidated model output; grounding runs on validated data only.
            raise LLMError("llm_invalid_output") from exc
        usage = data.get("usage") or {}
        return AnalysisResult(
            analysis=analysis,
            model=str(data.get("model") or self.model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )

    async def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatTurn:
        payload: dict[str, Any] = {
            "messages": messages_to_openai(system, messages),
            "temperature": 0.2,
            "max_tokens": 4000,
        }
        if tools:
            payload["tools"] = tools_to_openai(tools)
            payload["tool_choice"] = "auto"
        return turn_from_openai(await self._complete(payload))


def build_gateway(settings: Settings) -> LLMGateway | None:
    """The gateway for the selected provider, or None when it has no key (AI disabled)."""
    if settings.llm_provider == "groq":
        if settings.groq_api_key is None:
            return None
        return OpenAICompatibleGateway(
            api_key=settings.groq_api_key.get_secret_value(),
            model=settings.groq_model,
            base_url=settings.groq_base_url,
        )
    return AnthropicGateway(settings) if settings.anthropic_api_key else None
