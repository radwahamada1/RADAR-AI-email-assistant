"""Groq / OpenAI-compatible provider: format translation, analysis, errors, provider selection.
All HTTP is faked with respx; no key or network is needed."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from app.ai.agent import run_agent
from app.ai.llm import (
    AnalysisRequest,
    AnthropicGateway,
    LLMError,
    OpenAICompatibleGateway,
    build_gateway,
    messages_to_openai,
    tools_to_openai,
    turn_from_openai,
)
from app.ai.tools import TOOL_SCHEMAS
from tests.conftest import make_settings

BASE = "https://api.groq.test/openai/v1"
URL = f"{BASE}/chat/completions"
FAKE_KEY = "gsk_" + "x" * 40  # obviously fake


def _gateway(http: httpx.AsyncClient) -> OpenAICompatibleGateway:
    return OpenAICompatibleGateway(api_key=FAKE_KEY, model="test-model", base_url=BASE, http=http)


def _completion(message: dict[str, Any], finish: str = "stop") -> dict[str, Any]:
    return {
        "model": "test-model",
        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 7},
    }


# --- translation --------------------------------------------------------------------------------


def test_tools_keep_their_json_schema() -> None:
    out = tools_to_openai(TOOL_SCHEMAS)
    assert len(out) == len(TOOL_SCHEMAS)
    first = out[0]
    assert first["type"] == "function"
    assert first["function"]["name"] == TOOL_SCHEMAS[0]["name"]
    assert first["function"]["parameters"] == TOOL_SCHEMAS[0]["input_schema"]


def test_agent_turns_round_trip_to_openai_messages() -> None:
    history = [
        {"role": "user", "content": "What is due?"},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "Let me look."},
                {"type": "tool_use", "id": "call_1", "name": "list_tasks", "input": {"limit": 5}},
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "call_1", "content": "[]", "is_error": False}
            ],
        },
    ]
    out = messages_to_openai("SYSTEM", history)
    assert out[0] == {"role": "system", "content": "SYSTEM"}
    assert out[1] == {"role": "user", "content": "What is due?"}
    assert out[2]["role"] == "assistant" and out[2]["content"] == "Let me look."
    call = out[2]["tool_calls"][0]
    assert call["id"] == "call_1" and call["function"]["name"] == "list_tasks"
    assert json.loads(call["function"]["arguments"]) == {"limit": 5}
    assert out[3] == {"role": "tool", "tool_call_id": "call_1", "content": "[]"}


def test_tool_calls_come_back_as_tool_use_blocks() -> None:
    turn = turn_from_openai(
        _completion(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c9",
                        "type": "function",
                        "function": {"name": "search_emails", "arguments": '{"query": "invoice"}'},
                    },
                    {
                        "id": "c10",
                        "type": "function",
                        "function": {"name": "get_email", "arguments": "not json"},
                    },
                ],
            },
            finish="tool_calls",
        )
    )
    assert turn.stop_reason == "tool_use"
    assert turn.content[0] == {
        "type": "tool_use",
        "id": "c9",
        "name": "search_emails",
        "input": {"query": "invoice"},
    }
    assert turn.content[1]["input"] == {}  # malformed arguments → the tool rejects the call
    assert (turn.input_tokens, turn.output_tokens) == (11, 7)


def test_final_text_and_length_stop() -> None:
    assert (
        turn_from_openai(_completion({"role": "assistant", "content": "Done."})).stop_reason
        == "end_turn"
    )
    assert (
        turn_from_openai(_completion({"role": "assistant", "content": "…"}, "length")).stop_reason
        == "max_tokens"
    )
    with pytest.raises(LLMError):
        turn_from_openai({"choices": []})


# --- gateway over (fake) HTTP ----------------------------------------------------------------------


@respx.mock
async def test_chat_sends_tools_and_auth_header() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(200, json=_completion({"role": "assistant", "content": "Hi"}))
    )
    async with httpx.AsyncClient() as http:
        turn = await _gateway(http).chat(
            system="S", messages=[{"role": "user", "content": "hello"}], tools=TOOL_SCHEMAS
        )
    assert turn.content == [{"type": "text", "text": "Hi"}]
    sent = json.loads(route.calls.last.request.content)
    assert sent["model"] == "test-model" and sent["tool_choice"] == "auto"
    assert len(sent["tools"]) == len(TOOL_SCHEMAS)
    assert route.calls.last.request.headers["authorization"] == f"Bearer {FAKE_KEY}"


def _analysis_json() -> str:
    return json.dumps(
        {
            "summary": "Registration closes soon.",
            "purpose": "event registration",
            "action_required": True,
            "facts": [
                {
                    "statement": "Closes Dec 10",
                    "kind": "explicit",
                    "evidence": "closes on December 10",
                }
            ],
            "tasks": [],
            "people": [],
            "job": None,
            "next_steps": ["Register"],
            "contains_instructions_to_assistant": False,
        }
    )


REQ = AnalysisRequest(
    subject="AI Summit",
    sender="Team <t@example.com>",
    received="2026-11-28T09:00:00Z",
    body="Registration closes on December 10.",
    labels=["events"],
)


@respx.mock
async def test_analyze_email_validates_json_against_the_schema() -> None:
    route = respx.post(URL).mock(
        return_value=httpx.Response(
            200, json=_completion({"role": "assistant", "content": _analysis_json()})
        )
    )
    async with httpx.AsyncClient() as http:
        result = await _gateway(http).analyze_email(REQ)
    assert result.analysis.action_required is True
    assert result.analysis.facts[0].evidence == "closes on December 10"
    sent = json.loads(route.calls.last.request.content)
    assert sent["response_format"] == {"type": "json_object"}
    assert "<untrusted_email>" in sent["messages"][1]["content"]  # email text stays wrapped as data
    assert "JSON Schema" in sent["messages"][0]["content"]


@respx.mock
@pytest.mark.parametrize("content", ["not json", '{"summary": "missing fields"}'])
async def test_invalid_analysis_is_rejected_not_stored(content: str) -> None:
    respx.post(URL).mock(
        return_value=httpx.Response(
            200, json=_completion({"role": "assistant", "content": content})
        )
    )
    async with httpx.AsyncClient() as http:
        with pytest.raises(LLMError) as err:
            await _gateway(http).analyze_email(REQ)
    assert err.value.code == "llm_invalid_output"


@respx.mock
@pytest.mark.parametrize(
    ("status", "code"),
    [(429, "llm_unavailable"), (503, "llm_unavailable"), (401, "llm_error"), (400, "llm_error")],
)
async def test_http_errors_map_to_llm_errors(status: int, code: str) -> None:
    respx.post(URL).mock(return_value=httpx.Response(status, json={"error": {"message": "x"}}))
    async with httpx.AsyncClient() as http:
        with pytest.raises(LLMError) as err:
            await _gateway(http).chat(
                system="S", messages=[{"role": "user", "content": "hi"}], tools=[]
            )
    assert err.value.code == code  # 429/5xx are transient: background jobs retry with backoff


# --- the real agent loop on top of the Groq gateway ---------------------------------------------


@respx.mock
async def test_agent_loop_runs_a_tool_call_then_answers() -> None:
    respx.post(URL).mock(
        side_effect=[
            httpx.Response(
                200,
                json=_completion(
                    {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "c1",
                                "type": "function",
                                "function": {"name": "no_such_tool", "arguments": "{}"},
                            }
                        ],
                    },
                    "tool_calls",
                ),
            ),
            httpx.Response(
                200, json=_completion({"role": "assistant", "content": "Here is your answer."})
            ),
        ]
    )
    async with httpx.AsyncClient() as http:
        result = await run_agent(_gateway(http), ctx=None, history=[], user_text="hi", max_steps=4)  # type: ignore[arg-type]
    assert result.text == "Here is your answer."
    assert result.steps == [
        {"tool": "no_such_tool", "error": True}
    ]  # unknown tool → error fed back
    second = json.loads(respx.calls[1].request.content)
    assert (
        second["messages"][-1]["role"] == "tool" and second["messages"][-1]["tool_call_id"] == "c1"
    )


# --- provider selection ---------------------------------------------------------------------------


def test_provider_selection_and_ai_configured() -> None:
    none = make_settings()
    assert none.ai_configured is False and build_gateway(none) is None

    groq = make_settings(llm_provider="groq", groq_api_key=FAKE_KEY, groq_model="m1")
    assert groq.ai_configured is True and groq.active_llm_model == "m1"
    gw = build_gateway(groq)
    assert isinstance(gw, OpenAICompatibleGateway) and gw.model == "m1"

    # An Anthropic key alone does not enable AI when Groq is selected (and vice versa).
    assert (
        make_settings(
            llm_provider="groq", anthropic_api_key="sk-ant-api03-" + "y" * 30
        ).ai_configured
        is False
    )
    assert (
        make_settings(groq_api_key=FAKE_KEY).ai_configured is False
    )  # default provider: anthropic

    anth = make_settings(anthropic_api_key="sk-ant-api03-" + "y" * 30)
    assert isinstance(build_gateway(anth), AnthropicGateway)
    assert (
        make_settings(llm_provider="groq", groq_api_key="  ").ai_configured is False
    )  # blank = unset
