"""Bounded tool-use loop for the assistant (docs/AGENT_DESIGN.md).

The loop stops after ``agent_max_steps`` model calls, on a final text answer, or on a refusal.
History sent to the model is rebuilt from stored messages (text only); tool results from earlier
turns are not replayed, which keeps old untrusted content out of later turns.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from app.ai.llm import LLMError, LLMGateway, load_prompt
from app.ai.tools import TOOL_SCHEMAS, ToolContext, run_tool
from app.core.logging import get_logger

log = get_logger(__name__)
SYSTEM_PROMPT_VERSION = "assistant_system.v1"
MAX_HISTORY_MESSAGES = 20


@dataclass
class AgentResult:
    text: str
    steps: list[dict[str, Any]] = field(default_factory=list)  # tool names + error flags only
    input_tokens: int = 0
    output_tokens: int = 0
    stopped: str = "end_turn"


def _text_of(content: list[dict[str, Any]]) -> str:
    return "\n".join(b.get("text", "") for b in content if b.get("type") == "text").strip()


_DETAIL = {
    "concise": "Keep answers short: a few sentences or a brief list.",
    "detailed": "Give thorough answers: explain your reasoning and include the relevant details.",
}
_TONE = {
    "professional": "professional and polite",
    "friendly": "warm and friendly",
    "concise": "brief and to the point",
}


def user_preferences_note(detail: str, reply_tone: str) -> str:
    """The user's Settings → AI Assistant choices, appended to the system prompt. Only fixed
    strings from allowlists are used, never user-supplied text."""
    style = _DETAIL.get(detail, _DETAIL["concise"])
    tone = _TONE.get(reply_tone, _TONE["professional"])
    return f"\n\n## User preferences\n- {style}\n- When you draft a reply, make its tone {tone}."


async def run_agent(
    llm: LLMGateway,
    ctx: ToolContext,
    history: list[tuple[str, str]],
    user_text: str,
    *,
    max_steps: int,
    timezone: str = "UTC",
    detail: str = "concise",
    reply_tone: str = "professional",
) -> AgentResult:
    now = datetime.now(UTC)
    recent = [(role, text) for role, text in history[-MAX_HISTORY_MESSAGES:] if text]
    while recent and recent[0][0] != "user":  # the conversation must start with a user turn
        recent.pop(0)
    messages: list[dict[str, Any]] = [{"role": role, "content": text} for role, text in recent]
    messages.append(
        {
            "role": "user",
            "content": f"[Today is {now:%A %Y-%m-%d %H:%M} UTC; user timezone: {timezone}]"
            f"\n\n{user_text}",
        }
    )
    result = AgentResult(text="")
    system = load_prompt(SYSTEM_PROMPT_VERSION) + user_preferences_note(detail, reply_tone)
    for _step in range(max_steps):
        try:
            turn = await llm.chat(system=system, messages=messages, tools=TOOL_SCHEMAS)
        except LLMError as exc:
            log.warning("agent_llm_error", code=exc.code)
            result.stopped = exc.code
            result.text = "The assistant is unavailable right now. Please try again in a moment."
            return result
        result.input_tokens += turn.input_tokens
        result.output_tokens += turn.output_tokens
        if turn.stop_reason == "refusal":
            result.stopped = "refusal"
            result.text = "I can't help with that request."
            return result
        tool_uses = [b for b in turn.content if b.get("type") == "tool_use"]
        if not tool_uses or turn.stop_reason != "tool_use":
            result.text = _text_of(turn.content) or "(no answer)"
            result.stopped = turn.stop_reason
            return result
        messages.append({"role": "assistant", "content": turn.content})
        tool_results = []
        for block in tool_uses:
            name = str(block.get("name"))
            text, is_error = await run_tool(ctx, name, block.get("input"))
            result.steps.append({"tool": name, "error": is_error})  # arguments are not stored
            tool_results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": block.get("id"),
                    "content": text,
                    "is_error": is_error,
                }
            )
        messages.append({"role": "user", "content": tool_results})
    result.stopped = "max_steps"
    result.text = (
        "I stopped before finishing because this needed too many steps. "
        "Try a more specific question."
    )
    return result


def new_conversation_title(text: str) -> str:
    title = " ".join(text.split())[:60]
    return title or f"Conversation {uuid.uuid4().hex[:6]}"
