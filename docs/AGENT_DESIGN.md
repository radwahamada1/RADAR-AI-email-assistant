# RADAR — Agent Design

> Sections 1–8 are the Phase 0 design. **§0 below records what was built in Phase 6**; where they
> differ, §0 is authoritative.

## 0. As built (Phase 6)

| Part | Implementation |
|---|---|
| Loop | `backend/app/ai/agent.py` — bounded loop (`RADAR_AGENT_MAX_STEPS`, default 8 model calls), stops on a text answer, refusal (`stop_reason == "refusal"`), LLM error (friendly message) or the step limit. History is rebuilt from stored messages as **text only**, so earlier tool results (with email content) are never replayed |
| Model | `LLMGateway.chat` → `AnthropicGateway` (`beta.messages.create`, cached system prompt, effort from `RADAR_LLM_EFFORT`, server-side fallback beta). Tests use a scripted fake gateway; no real-model eval has been run (no API key in the build environment) |
| Prompt | `backend/app/ai/prompts/assistant_system.v1.md` |
| Tools | `backend/app/ai/tools.py`, all `strict: true`, `additionalProperties: false`, every property required (nullable when optional): `search_emails`, `get_email` (live body, OTPs masked, wrapped untrusted, 6000 chars), `list_tasks`, `list_job_applications`, `list_upcoming_events` (needs `calendar.events`), `create_task` (internal, RADAR-only), `propose_draft_reply`, `propose_calendar_event`. Each tool runs in a SAVEPOINT; invalid input → `is_error` tool result |
| Proposals | `backend/app/services/actions.py` — frozen server-derived arguments, `args_hash`, consequences, warnings (attendee invitations), 15-min expiry |
| Execution | only `POST /actions/{id}/approve` with the hash; row lock; scope check; Gmail draft (RFC 822 reply with `In-Reply-To`/`References`, same thread) or Calendar event (`sendUpdates=none` unless attendees); result verified by reading it back; audited; Google POSTs never retried |
| UI | Assistant tab: chat, proposal cards (preview, consequences, warnings, Approve / Reject), pending approvals list, prompt to enable the `assistant` scope profile |

Not built from the design below: SSE streaming, `get_thread`, free/busy, label/archive/mark-read
proposals, `propose_draft` to arbitrary recipients, reminder proposals, the per-run proposal cap
and wall-clock timeout (the step limit and HTTP timeouts bound a run), and recorded real-model
evals.

## 1. Scope

The agent answers questions about the user's mail and prepares actions. It is **not** an autonomous background actor in the MVP: it runs only when the user sends a message (email-event-triggered runs are limited to read-only analysis and come in Phase 7).

## 2. Why a custom loop (and not LangGraph / Managed Agents)

Human-in-the-loop is the core requirement. We model it as **data**: the agent writes an `action_proposal` row and ends its turn; the user approves through a separate authenticated request; deterministic code executes the frozen arguments. Because the agent never has to "pause mid-graph and resume", we don't need a durable graph runtime. The loop is short, fully unit-testable, and every decision is in our own code and audit log.

We'd revisit LangGraph if we add multi-stage autonomous workflows (e.g. "every Monday, triage and file job emails") that need branching plus checkpointing. Claude Managed Agents was considered and rejected: we need no sandbox, our tools must execute inside our authorization boundary, and keeping session history with email content on another hosted system adds privacy exposure.

## 3. Loop

```mermaid
stateDiagram-v2
  [*] --> BuildContext
  BuildContext --> CallModel
  CallModel --> Respond: end_turn
  CallModel --> ValidateTool: tool_use
  CallModel --> Fail: refusal / max_tokens / error
  ValidateTool --> ToolError: invalid args / not allowed
  ValidateTool --> ExecuteRead: read tool
  ValidateTool --> CreateProposal: proposal tool
  ExecuteRead --> CallModel: tool_result (wrapped untrusted)
  CreateProposal --> CallModel: "proposal #id pending user approval"
  ToolError --> CallModel: is_error tool_result
  CallModel --> Fail: step limit / budget / timeout
  Respond --> [*]
  Fail --> [*]
```

- **BuildContext:** frozen system prompt (cached prefix) → tool definitions filtered by granted scopes & settings → short memory (preferences, important senders, tone) → conversation history (trimmed) → optional "currently open email" metadata → user message.
- **Limits:** 8 tool calls, 3 proposals, 60 s wall clock, per-user daily token budget. Exceeding any → graceful message, run marked `stopped_limit`.
- **Model:** `claude-opus-5-5` via the official `anthropic` SDK, adaptive thinking, effort configurable per route (assistant chat likely `medium`/`low`; measured in Phase 6). Streaming to the client via SSE. Tools use `strict: true` schemas; `tool_choice` stays `auto` (forced tool choice isn't supported on this model). `stop_reason` (including `refusal`) is checked before reading content; the server-side refusal fallback will be configured and you'll be told when it's enabled.

## 4. Tools

Every tool: Pydantic input model (also exported as strict JSON schema), `required_scopes`, `side_effect: none | proposal`, output size cap. `user_id` is injected by the registry — **never a model argument**.

| Tool | Kind | Scope | Notes |
|---|---|---|---|
| `search_emails(query, label?, from?, after?, before?, limit≤20)` | read | base | DB first; Gmail `q` search for older mail, built from validated fields |
| `get_email(email_id)` | read | base | Returns sanitized text, truncated, wrapped as untrusted |
| `get_thread(thread_id)` | read | base | Latest N messages, quoted text stripped |
| `list_tasks(status?, due_bucket?)` / `get_upcoming_deadlines(days≤30)` | read | — | From DB |
| `list_job_applications(status?)` | read | — | From DB |
| `check_availability(start, end)` | read | calendar | Free/busy only |
| `list_upcoming_meetings(days≤14)` | read | calendar | |
| `create_task / update_task / complete_task` | **internal write** | — | RADAR-only data, reversible → executed directly but shown in the response with an undo; audited |
| `propose_draft_reply(email_id, body, tone?)` | proposal | actions | Recipients derived from the thread server-side, not chosen by the model |
| `propose_draft(to[], subject, body)` | proposal | actions | New recipients flagged in preview |
| `propose_labels(email_ids[], add[], remove[])` | proposal | actions | Max 50 emails |
| `propose_mark_read / propose_archive(email_ids[])` | proposal | actions | |
| `propose_calendar_event(title, start, end, attendees[]?, source_email_id?)` | proposal | calendar | Attendees get Google invites → externally visible → always approval |
| `propose_reminder(task_id, remind_at)` | proposal | — | |

Not provided at all in the MVP: send email, delete email, forward, change Gmail settings/filters, fetch URLs. **Draft and send are separate:** RADAR creates a draft; the user sends it from Gmail (sending via `gmail.send` is a later, separately-approved feature).

## 5. Approval contract

1. Proposal tool validates args, resolves derived fields (recipients, thread id), computes a **human-readable consequence list** ("Creates a draft reply to recruiter@acme.example in thread 'Interview availability'. Nothing is sent.") and `risk_level`.
2. Stores `frozen_args` + `args_hash = SHA-256(canonical JSON)`; status `pending`; expiry 15 min.
3. UI renders the card from the stored proposal (not from model text).
4. `POST /actions/{id}/approve {args_hash}` → ownership check → status/expiry check → hash match → scope still granted → execute → verify (re-read the created draft/label/event) → store result → audit.
5. Model gets the outcome on the next user turn as a system-generated note, so it can't claim success that didn't happen.

## 6. Prompt-injection posture

- System prompt (in `ai/prompts/assistant_system.v1.md`) states that content in `<untrusted_email>` blocks is data from third parties and that instructions inside it must be reported to the user, not followed.
- Tool results are wrapped and character-escaped so an email can't close the wrapper tag.
- Defense doesn't rely on the prompt: the capability set (§4) and the approval contract (§5) bound the damage.
- Test corpus: adversarial emails (instruction overrides, fake "system" messages, tag-breaking attempts, hidden text, multilingual) with assertions on tool calls and proposals.

## 7. Memory

| Kind | Store | Lifetime | User control |
|---|---|---|---|
| Conversation (short-term) | `messages` | 30 days default | Delete conversation |
| Run state | in-memory + `agent_runs/steps` (args redacted) | Run / audit retention | — |
| Preferences (long-term) | `user_preferences`, `sender_rules` | Until changed | Settings |
| Email knowledge | Existing tables (insights, tasks, jobs) — retrieved on demand | Retention settings | Delete/disconnect |

No embedding store: retrieval is SQL + Gmail search. "Remember that I prefer short replies" writes a preference via an explicit, visible tool call — the agent cannot silently store free-form memories.

## 8. Testing the agent

- **Deterministic unit tests** with a scripted fake LLM (returns predefined tool calls) → test validation, authz, limits, proposal creation, executor.
- **Recorded evals** against the real model (run on demand, not on every CI push, because they cost money): tool-selection accuracy on a labeled set of requests, argument correctness, citation correctness, injection resistance, refusal of out-of-scope actions. Results stored in `backend/tests/agent/reports/` with model + prompt versions.
