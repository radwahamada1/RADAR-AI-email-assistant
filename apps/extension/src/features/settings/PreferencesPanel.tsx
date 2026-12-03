import { Trash2 } from "lucide-react";
import { useCallback, useState, type FormEvent, type ReactNode } from "react";

import { Button } from "../../components/ui/Button";
import { ErrorState, Loading, SectionTitle } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { Theme } from "../../hooks/useTheme";
import type { ViewProps } from "../../sidepanel/api";
import type { AccountView } from "../../shared/messages";
import type { OpInput, PreferencesView } from "../../shared/ops";
import { errorMessage } from "../../utils/format";
import { CleanupPanel } from "./CleanupPanel";

const COMPOSE = "https://www.googleapis.com/auth/gmail.compose";
const CALENDAR = "https://www.googleapis.com/auth/calendar.events";
const MODIFY = "https://www.googleapis.com/auth/gmail.modify";

type Changes = OpInput<"updatePreferences">["body"];

/** Centralized settings. Every control saves immediately and persists on the server. */
export function PreferencesPanel({
  op,
  onSignedOut,
  accounts,
  onEnableAssistant,
  onEnableInbox,
  theme,
  onThemeChange,
}: ViewProps & {
  accounts: AccountView[];
  onEnableAssistant: () => Promise<void>;
  onEnableInbox?: () => Promise<void>;
  theme?: Theme;
  onThemeChange?: (theme: Theme) => void;
}) {
  const prefs = useLoad(useCallback(() => op("preferences", {}), [op]), onSignedOut);
  const rules = useLoad(useCallback(() => op("senderRules", {}), [op]), onSignedOut);
  const [pattern, setPattern] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<"assistant" | "inbox" | null>(null);

  const save = async (changes: Changes) => {
    setError(null);
    try {
      prefs.set(await op("updatePreferences", { body: changes }));
    } catch (e) {
      setError(codeOf(e));
    }
  };
  const addRule = async (ev: FormEvent) => {
    ev.preventDefault();
    if (rules.state.status !== "ready" || pattern.trim().length < 3) return;
    setError(null);
    try {
      const rule = await op("addSenderRule", { body: { pattern: pattern.trim().toLowerCase(), effect: "important" } });
      rules.set([...rules.state.data.filter((r) => r.id !== rule.id), rule]);
      setPattern("");
    } catch (e) {
      setError(codeOf(e));
    }
  };
  const removeRule = async (id: string) => {
    if (rules.state.status !== "ready") return;
    try {
      await op("deleteSenderRule", { id });
      rules.set(rules.state.data.filter((r) => r.id !== id));
    } catch (e) {
      setError(codeOf(e));
    }
  };
  const grant = async (which: "assistant" | "inbox", fn: () => Promise<void>) => {
    setBusy(which);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(codeOf(e));
    } finally {
      setBusy(null);
    }
  };

  const hasActions = accounts.some((a) => a.scopes.includes(COMPOSE) && a.scopes.includes(CALENDAR));
  const canManage = accounts.some((a) => a.scopes.includes(MODIFY));
  const p: PreferencesView | null = prefs.state.status === "ready" ? prefs.state.data : null;

  return (
    <>
      {prefs.state.status === "loading" && <Loading />}
      {prefs.state.status === "error" && <ErrorState code={prefs.state.code} onRetry={prefs.reload} />}
      {p && (
        <>
          <Section title="Appearance">
            <Choice
              label="Theme"
              value={theme ?? p.theme}
              options={[
                ["system", "System"],
                ["light", "Light"],
                ["dark", "Dark"],
              ]}
              onChange={(v) => {
                onThemeChange?.(v as Theme);
                void save({ theme: v as Theme });
              }}
            />
          </Section>

          <Section title="Automation">
            <Toggle
              label="Detect tasks automatically"
              hint="Deadlines, registrations, payments, documents and requests found in your email become tasks."
              checked={p.auto_extract_tasks}
              onChange={(v) => void save({ auto_extract_tasks: v })}
            />
            <Toggle
              label="Detect events automatically"
              hint="Meetings, appointments and events found in your email are added to RADAR's calendar."
              checked={p.auto_extract_events}
              onChange={(v) => void save({ auto_extract_events: v })}
            />
            <label className="block">
              <span className="flex items-center justify-between text-[13px] text-fg">
                Confirm automatically when RADAR is at least
                <span className="tabular-nums text-muted">{Math.round(p.auto_confirm_confidence * 100)}% sure</span>
              </span>
              <input
                type="range"
                aria-label="Auto-confirm confidence"
                min={50}
                max={100}
                step={5}
                value={Math.round(p.auto_confirm_confidence * 100)}
                onChange={(e) => void save({ auto_confirm_confidence: Number(e.target.value) / 100 })}
                className="w-full"
              />
              <span className="block text-[11px] text-muted">
                Below this, or when the date is unclear, RADAR asks you to confirm. 100% = always ask.
              </span>
            </label>
            <Choice
              label="Treat as important from"
              value={p.important_min_priority}
              options={[
                ["critical", "Critical only"],
                ["high", "High and above"],
                ["medium", "Medium and above"],
              ]}
              onChange={(v) => void save({ important_min_priority: v as "critical" | "high" | "medium" })}
            />
            <Toggle
              label="Suggest archiving low-priority mail"
              hint="Asks for your approval first. Nothing is archived, moved or deleted without it."
              checked={p.low_priority_suggestions}
              onChange={(v) => void save({ low_priority_suggestions: v })}
            />
          </Section>

          <Section title="Notifications">
            <Toggle
              label="Notifications"
              hint="Master switch for RADAR notifications and the toolbar badge count."
              checked={p.notifications_enabled}
              onChange={(v) => void save({ notifications_enabled: v })}
            />
            <div className={`space-y-2 ${p.notifications_enabled ? "" : "pointer-events-none opacity-50"}`}>
              <Toggle label="Important new email" hint="" checked={p.notify_important_email} onChange={(v) => void save({ notify_important_email: v })} />
              <Toggle label="New tasks and deadlines" hint="" checked={p.notify_new_tasks} onChange={(v) => void save({ notify_new_tasks: v })} />
              <Toggle label="New calendar events" hint="" checked={p.notify_new_events} onChange={(v) => void save({ notify_new_events: v })} />
              <Toggle label="Suggestions that need approval" hint="" checked={p.notify_suggestions} onChange={(v) => void save({ notify_suggestions: v })} />
              <Toggle
                label="Desktop pop-ups"
                hint="Show Chrome notifications. When off, everything still appears in the Notification Center."
                checked={p.desktop_notifications}
                onChange={(v) => void save({ desktop_notifications: v })}
              />
            </div>
          </Section>

          <Section title="Calendar">
            <Choice
              label="Default view"
              value={p.calendar_default_view}
              options={[
                ["month", "Month"],
                ["week", "Week"],
              ]}
              onChange={(v) => void save({ calendar_default_view: v as "month" | "week" })}
            />
            <Toggle
              label="Add confident events automatically"
              hint="Otherwise detected events wait for you to confirm them."
              checked={p.calendar_auto_add}
              onChange={(v) => void save({ calendar_auto_add: v })}
            />
          </Section>

          <Section title="AI Assistant">
            <Toggle
              label="AI summaries and task extraction"
              hint="Sends the text of non-bulk emails to the AI provider for analysis. Classification and priority always run locally on RADAR's server."
              checked={p.ai_enabled}
              onChange={(v) => void save({ ai_enabled: v })}
            />
            <Choice
              label="Answer style"
              value={p.assistant_detail}
              options={[
                ["concise", "Concise"],
                ["detailed", "Detailed"],
              ]}
              onChange={(v) => void save({ assistant_detail: v as "concise" | "detailed" })}
            />
            <Choice
              label="Reply tone for drafts"
              value={p.reply_tone}
              options={[
                ["professional", "Professional"],
                ["friendly", "Friendly"],
                ["concise", "Concise"],
              ]}
              onChange={(v) => void save({ reply_tone: v as "professional" | "friendly" | "concise" })}
            />
          </Section>
        </>
      )}

      <Section title="Important senders">
        <p className="text-[12px] text-muted">Email from these addresses or domains is always ranked higher.</p>
        <form onSubmit={(e) => void addRule(e)} className="flex gap-1.5">
          <input
            aria-label="Sender address or domain"
            placeholder="name@company.com or company.com"
            value={pattern}
            maxLength={320}
            onChange={(e) => setPattern(e.target.value)}
            className="min-w-0 flex-1 rounded-[8px] border border-border bg-bg px-2 py-1"
          />
          <Button type="submit">Add</Button>
        </form>
        {rules.state.status === "ready" && rules.state.data.length > 0 && (
          <ul className="space-y-1">
            {rules.state.data.map((r) => (
              <li key={r.id} className="flex items-center justify-between rounded-[8px] bg-surface px-2 py-1 text-[12px]">
                <span>
                  {r.pattern}
                  {r.effect === "muted" && <span className="ml-1 text-muted">(muted)</span>}
                </span>
                <Button
                  variant="ghost"
                  aria-label={`Remove ${r.pattern}`}
                  className="px-1 py-0.5"
                  icon={<Trash2 aria-hidden size={13} />}
                  onClick={() => void removeRule(r.id)}
                />
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Assistant actions">
        {hasActions ? (
          <p className="text-[12px] text-muted">
            Enabled. The assistant can prepare Gmail drafts and calendar events. Each one runs only after you approve it. RADAR never sends email.
          </p>
        ) : (
          <>
            <p className="text-[12px] text-muted">
              Let the assistant prepare Gmail drafts (never sent) and calendar events, each only after your approval. Google will ask for two extra
              permissions; you can untick them and RADAR keeps working read-only.
            </p>
            <Button disabled={busy !== null} onClick={() => void grant("assistant", onEnableAssistant)}>
              {busy === "assistant" ? "Waiting for Google…" : "Allow drafts and calendar events"}
            </Button>
          </>
        )}
      </Section>

      <Section title="Inbox actions">
        {canManage ? (
          <p className="text-[12px] text-muted">
            Enabled. Bulk actions (read/unread, archive, labels, Trash) and cleanup sync with Gmail. RADAR can move mail to Trash but never deletes it
            permanently.
          </p>
        ) : (
          <>
            <p className="text-[12px] text-muted">
              Needed for bulk actions and cleanup. Google will ask to let RADAR manage labels and move mail to Trash (it cannot delete permanently).
              Your Google Cloud project must list the <code>gmail.modify</code> scope on its consent screen.
            </p>
            {onEnableInbox && (
              <Button disabled={busy !== null} onClick={() => void grant("inbox", onEnableInbox)}>
                {busy === "inbox" ? "Waiting for Google…" : "Allow inbox actions"}
              </Button>
            )}
          </>
        )}
      </Section>

      {p && (
        <Section title="Cleanup">
          <CleanupPanel
            op={op}
            onSignedOut={onSignedOut}
            prefs={p}
            onSave={(changes) => save(changes as Changes)}
            onNeedsPermission={() => setError("scope_required_manage")}
          />
        </Section>
      )}
      {error && (
        <p role="alert" className="text-[12px] text-critical">
          {error === "scope_required_manage"
            ? "Allow inbox actions above first."
            : errorMessage(error)}
        </p>
      )}
    </>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="space-y-2 rounded-[12px] border border-border bg-bg p-3">
      <SectionTitle>{title}</SectionTitle>
      {children}
    </div>
  );
}

function Toggle({ label, hint, checked, onChange }: { label: string; hint: string; checked: boolean; onChange: (v: boolean) => void }) {
  return (
    <label className="flex items-start justify-between gap-3">
      <span>
        <span className="block text-[13px] text-fg">{label}</span>
        {hint && <span className="block text-[11px] text-muted">{hint}</span>}
      </span>
      <input type="checkbox" role="switch" checked={checked} onChange={(e) => onChange(e.target.checked)} className="mt-1" />
    </label>
  );
}

function Choice({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: string;
  options: [string, string][];
  onChange: (value: string) => void;
}) {
  return (
    <label className="flex items-center justify-between gap-2 text-[13px] text-fg">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} className="rounded-full border border-border bg-bg px-2 py-0.5 text-[12px]">
        {options.map(([v, name]) => (
          <option key={v} value={v}>
            {name}
          </option>
        ))}
      </select>
    </label>
  );
}
