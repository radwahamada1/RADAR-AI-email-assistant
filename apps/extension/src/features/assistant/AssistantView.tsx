import { Plus, Send, Sparkles, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";

import { Button } from "../../components/ui/Button";
import { Empty, ErrorState, Loading } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { ChatMessageView, ProposalView } from "../../shared/ops";
import { errorMessage } from "../../utils/format";
import { ProposalCard } from "./ProposalCard";

const EXAMPLES = ["What needs my attention today?", "Which job applications are waiting on me?", "Summarize unread finance emails"];

/** Chat with the agent. Actions it prepares appear as cards that require explicit approval. */
export function AssistantView({ op, onSignedOut, onNeedsPermission }: ViewProps & { onNeedsPermission: () => void }) {
  const caps = useLoad(useCallback(() => op("capabilities", {}), [op]), onSignedOut);
  const pending = useLoad(useCallback(() => op("pendingActions", {}), [op]), onSignedOut);
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageView[]>([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    // Block body on purpose: newer Chromium returns a Promise from scrollIntoView, and an effect
    // must not return anything but a cleanup function.
    void endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, sending]);

  if (caps.state.status === "loading") return <Loading />;
  if (caps.state.status === "error") return <ErrorState code={caps.state.code} onRetry={caps.reload} />;
  const c = caps.state.data;

  const send = async (value: string, ev?: FormEvent) => {
    ev?.preventDefault();
    const trimmed = value.trim();
    if (!trimmed || sending) return;
    setSending(true);
    setError(null);
    const optimistic: ChatMessageView = {
      id: crypto.randomUUID(),
      role: "user",
      content: trimmed,
      created_at: new Date().toISOString(),
      email_ids: [],
      proposals: [],
    };
    setMessages((m) => [...m, optimistic]);
    setText("");
    try {
      const reply = await op("assistantSend", {
        body: {
          conversation_id: conversationId,
          text: trimmed,
          timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC",
        },
      });
      setConversationId(reply.conversation_id);
      setMessages((m) => [...m, reply.message]);
    } catch (e) {
      const code = codeOf(e);
      if (code === "signed_out") return onSignedOut();
      setError(code);
      setMessages((m) => m.filter((x) => x.id !== optimistic.id));
      setText(trimmed);
    } finally {
      setSending(false);
    }
  };

  const updateProposal = (p: ProposalView) => {
    setMessages((m) => m.map((msg) => ({ ...msg, proposals: msg.proposals.map((x) => (x.id === p.id ? p : x)) })));
    if (pending.state.status === "ready") {
      pending.set({ items: pending.state.data.items.filter((x) => x.id !== p.id) });
    }
  };
  const inChat = new Set(messages.flatMap((m) => m.proposals.map((p) => p.id)));
  const otherPending = pending.state.status === "ready" ? pending.state.data.items.filter((p) => !inChat.has(p.id)) : [];

  const reset = async () => {
    if (conversationId) {
      try {
        await op("deleteConversation", { id: conversationId });
      } catch {
        // deleting history is best-effort; the chat is cleared locally either way
      }
    }
    setConversationId(null);
    setMessages([]);
    pending.reload();
  };

  if (!c.ai) {
    const waiting = pending.state.status === "ready" ? pending.state.data.items.filter((p) => p.status === "pending") : [];
    return (
      <section className="space-y-4">
        <div className="space-y-2 py-4 text-center">
          <Sparkles aria-hidden className="mx-auto text-muted" />
          <h1 className="text-[16px] font-semibold">Assistant unavailable</h1>
          <p className="text-muted">{errorMessage("ai_not_configured")}</p>
        </div>
        <div className="space-y-1.5 rounded-[12px] bg-surface p-3 text-[12px] text-muted">
          <p className="font-medium text-fg">To turn on the AI assistant</p>
          <ol className="list-decimal space-y-0.5 pl-4">
            <li>Create an API key at console.anthropic.com.</li>
            <li>
              On the RADAR computer run <code className="rounded bg-bg px-1">scripts\windows\configure.ps1</code> and paste it (typed hidden).
            </li>
            <li>
              Restart RADAR (<code className="rounded bg-bg px-1">stop.ps1</code>, then <code className="rounded bg-bg px-1">start.ps1</code>).
            </li>
          </ol>
          <p>Until then, RADAR still detects deadlines, events and urgent email with its built-in rules.</p>
        </div>
        {waiting.length > 0 && (
          <div className="space-y-2">
            <p className="text-[12px] font-semibold uppercase tracking-wide text-muted">Waiting for your approval</p>
            {waiting.map((p) => (
              <ProposalCard key={p.id} proposal={p} op={op} onChanged={updateProposal} onNeedsPermission={onNeedsPermission} />
            ))}
          </div>
        )}
      </section>
    );
  }

  return (
    <section aria-labelledby="assistant-title" className="flex min-h-full flex-col gap-3">
      <div className="flex items-center justify-between">
        <h1 id="assistant-title" className="text-[18px] font-semibold">
          Assistant
        </h1>
        {messages.length > 0 && (
          <Button variant="ghost" icon={conversationId ? <Trash2 aria-hidden size={14} /> : <Plus aria-hidden size={14} />} onClick={() => void reset()}>
            New chat
          </Button>
        )}
      </div>
      {(!c.can_create_drafts || !c.can_create_events) && (
        <p className="rounded-[var(--radius-control)] bg-surface p-2 text-[12px] text-muted">
          The assistant can read and answer. To let it prepare Gmail drafts and calendar events (always with your approval),{" "}
          <button type="button" className="text-signal underline" onClick={onNeedsPermission}>
            allow assistant actions
          </button>
          .
        </p>
      )}

      {otherPending.length > 0 && (
        <div className="space-y-2">
          <p className="text-[12px] font-semibold text-muted">Waiting for your approval</p>
          {otherPending.map((p) => (
            <ProposalCard key={p.id} proposal={p} op={op} onChanged={updateProposal} onNeedsPermission={onNeedsPermission} />
          ))}
        </div>
      )}

      <div aria-live="polite" className="flex-1 space-y-3">
        {messages.length === 0 && (
          <div className="space-y-2">
            <Empty>Ask about your email, tasks, deadlines or applications. RADAR never sends or deletes anything on its own.</Empty>
            <div className="flex flex-wrap justify-center gap-1.5">
              {EXAMPLES.map((ex) => (
                <Button key={ex} className="text-[12px]" onClick={() => void send(ex)}>
                  {ex}
                </Button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m) => (
          <div key={m.id} className={m.role === "user" ? "flex justify-end" : "space-y-2"}>
            <p
              className={`whitespace-pre-wrap rounded-[var(--radius-card)] px-3 py-2 ${
                m.role === "user" ? "max-w-[85%] bg-signal text-white" : "bg-surface"
              }`}
            >
              {m.content}
            </p>
            {m.proposals.map((p) => (
              <ProposalCard key={p.id} proposal={p} op={op} onChanged={updateProposal} onNeedsPermission={onNeedsPermission} />
            ))}
          </div>
        ))}
        {sending && (
          <p role="status" className="text-[12px] text-muted">
            RADAR is thinking…
          </p>
        )}
        <div ref={endRef} />
      </div>

      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
      <form onSubmit={(e) => void send(text, e)} className="sticky bottom-0 flex gap-1.5 bg-bg pt-1">
        <label htmlFor="assistant-input" className="sr-only">
          Message
        </label>
        <textarea
          id="assistant-input"
          rows={2}
          maxLength={4000}
          value={text}
          placeholder="Ask RADAR…"
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(text);
            }
          }}
          className="min-w-0 flex-1 resize-none rounded-[var(--radius-control)] border border-border bg-bg px-2 py-1.5"
        />
        <Button type="submit" variant="primary" aria-label="Send" disabled={sending || !text.trim()} icon={<Send aria-hidden size={14} />} />
      </form>
    </section>
  );
}
