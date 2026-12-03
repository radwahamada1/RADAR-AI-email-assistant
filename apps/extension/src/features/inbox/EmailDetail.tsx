import { ArrowLeft, ExternalLink, Sparkles, Tag } from "lucide-react";
import { useCallback, useState } from "react";

import { Button } from "../../components/ui/Button";
import { Card, ErrorState, LABEL_NAMES, LabelChip, Loading, PriorityBadge, SectionTitle } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import { LABELS, type EmailDetailView } from "../../shared/ops";
import { dueLabel, errorMessage, shortDate } from "../../utils/format";

const FACTOR_NAMES: Record<string, string> = {};
function factorName(factor: string): string {
  return FACTOR_NAMES[factor] ?? factor.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** Email detail: AI insight with evidence, tasks, priority reasons, labels (correctable), body. */
export function EmailDetail({ id, op, onSignedOut, onBack }: ViewProps & { id: string; onBack: () => void }) {
  const load = useCallback(() => op("emailDetail", { id }), [op, id]);
  const { state, reload, set } = useLoad(load, onSignedOut, [id]);
  const [editing, setEditing] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const back = (
    <Button variant="ghost" onClick={onBack} icon={<ArrowLeft aria-hidden size={14} />} className="-ml-2">
      Back
    </Button>
  );
  if (state.status === "loading") return <div>{back}<Loading what="email" /></div>;
  if (state.status === "error") return <div>{back}<ErrorState code={state.code} onRetry={reload} /></div>;
  const e = state.data;

  const analyze = async () => {
    try {
      const r = await op("analyzeEmail", { id });
      setNotice(r.queued ? "RADAR is analysing this email. Check back in a moment." : explainSkip(r.reason));
    } catch (err) {
      setNotice(errorMessage(codeOf(err)));
    }
  };

  return (
    <article aria-labelledby="email-subject" className="space-y-4">
      {back}
      <header className="space-y-1">
        <div className="flex items-start justify-between gap-2">
          <h1 id="email-subject" className="text-[16px] font-semibold leading-snug">
            {e.subject || "(no subject)"}
          </h1>
          <PriorityBadge level={e.priority_level} />
        </div>
        <p className="text-[12px] text-muted">
          {e.from_name ? `${e.from_name} <${e.from_address ?? ""}>` : e.from_address} · {shortDate(e.internal_date)}
        </p>
        <div className="flex flex-wrap items-center gap-1">
          {e.categories.map((c) => (
            <LabelChip key={c} label={c} uncertain={e.uncertain_categories.includes(c)} />
          ))}
          <Button variant="ghost" className="px-1.5 py-0.5 text-[11px]" icon={<Tag aria-hidden size={12} />} onClick={() => setEditing((v) => !v)}>
            {editing ? "Close" : "Fix labels"}
          </Button>
        </div>
        {editing && (
          <LabelEditor
            current={e.categories}
            onSave={async (labels) => {
              await op("correctLabels", { id, body: { labels } });
              set({ ...e, categories: labels, uncertain_categories: [], labels_corrected: true });
              setEditing(false);
              setNotice("Thanks. RADAR will learn from this correction.");
            }}
          />
        )}
      </header>

      {notice && (
        <p role="status" className="rounded-[var(--radius-control)] bg-signal-soft px-2 py-1.5 text-[12px] text-fg">
          {notice}
        </p>
      )}

      <Insight email={e} onAnalyze={() => void analyze()} />

      {e.tasks.length > 0 && (
        <div className="space-y-2">
          <SectionTitle count={e.tasks.length}>Tasks from this email</SectionTitle>
          <ul className="space-y-1.5">
            {e.tasks.map((t) => (
              <li key={t.id} className="rounded-[var(--radius-control)] border border-border p-2">
                <p className="font-medium">{t.title}</p>
                <p className="text-[12px] text-muted">{dueLabel(t.due_at, t.due_precision, t.due_text)}</p>
                {t.evidence && <p className="mt-1 border-l-2 border-border pl-2 text-[11px] text-muted">“{t.evidence}”</p>}
              </li>
            ))}
          </ul>
        </div>
      )}

      {e.priority_reasons.length > 0 && (
        <details className="text-[12px]">
          <summary className="cursor-pointer text-muted">Why this priority? (score {e.priority_score ?? "–"})</summary>
          <ul className="mt-1 space-y-0.5">
            {e.priority_reasons.map((r) => (
              <li key={r.factor} className="flex justify-between">
                <span>{factorName(r.factor)}</span>
                <span className={`tabular-nums ${r.points >= 0 ? "text-fg" : "text-muted"}`}>
                  {r.points > 0 ? "+" : ""}
                  {r.points}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}

      <div className="space-y-2">
        <SectionTitle>Message</SectionTitle>
        {e.attachments.length > 0 && (
          <p className="text-[12px] text-muted">Attachments: {e.attachments.map((a) => a.filename).join(", ")}</p>
        )}
        <pre className="whitespace-pre-wrap break-words font-sans text-[12px] leading-relaxed">{e.body_text || e.snippet}</pre>
        {e.body_truncated && <p className="text-[11px] text-muted">Message shortened.</p>}
        <a
          href={`https://mail.google.com/mail/u/0/#all/${encodeURIComponent(e.thread_id)}`}
          target="_blank"
          rel="noreferrer noopener"
          className="inline-flex items-center gap-1 text-[12px] text-signal hover:underline"
        >
          Open Gmail <ExternalLink aria-hidden size={12} />
        </a>
      </div>
    </article>
  );
}

function explainSkip(reason: string | null): string {
  if (reason === "ai_disabled") return "AI analysis is turned off in Settings.";
  if (reason === "ai_not_configured") return errorMessage("ai_not_configured");
  if (reason === "daily_limit") return "Today's AI analysis limit was reached. Try again tomorrow.";
  if (reason === "already_analyzed") return "This email is already analysed.";
  return "RADAR could not analyse this email right now.";
}

function Insight({ email, onAnalyze }: { email: EmailDetailView; onAnalyze: () => void }) {
  const insight = email.insight;
  if (!insight) {
    return (
      <Card className="bg-surface">
        <p className="text-[12px] text-muted">
          {email.insight_state === "queued"
            ? "RADAR is analysing this email…"
            : email.insight_state === "failed"
              ? "AI analysis failed for this email."
              : "No AI summary for this email."}
        </p>
        {email.insight_state !== "queued" && (
          <Button className="mt-2" icon={<Sparkles aria-hidden size={14} />} onClick={onAnalyze}>
            Analyse with AI
          </Button>
        )}
      </Card>
    );
  }
  return (
    <Card className="space-y-2 bg-surface">
      <p className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wide text-signal">
        <Sparkles aria-hidden size={12} /> Summary
      </p>
      <p>{insight.summary}</p>
      {insight.facts.length > 0 && (
        <ul className="space-y-1">
          {insight.facts.map((f, i) => (
            <li key={i} className="text-[12px]">
              {f.statement}
              {f.kind !== "explicit" && <span className="ml-1 text-[10px] uppercase text-muted">({f.kind})</span>}
              <span className="block border-l-2 border-border pl-2 text-[11px] text-muted">“{f.evidence}”</span>
            </li>
          ))}
        </ul>
      )}
      {insight.next_steps.length > 0 && (
        <div>
          <p className="text-[11px] font-semibold text-muted">Suggested next steps</p>
          <ul className="list-disc pl-4 text-[12px]">
            {insight.next_steps.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </div>
      )}
      <p className="text-[10px] text-muted">AI-generated · check important details in the original email.</p>
    </Card>
  );
}

function LabelEditor({ current, onSave }: { current: string[]; onSave: (labels: (typeof LABELS)[number][]) => Promise<void> }) {
  const [selected, setSelected] = useState<Set<string>>(new Set(current));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  return (
    <fieldset className="mt-2 rounded-[var(--radius-control)] border border-border p-2">
      <legend className="px-1 text-[11px] text-muted">Correct labels</legend>
      <div className="grid grid-cols-2 gap-1">
        {LABELS.map((l) => (
          <label key={l} className="flex items-center gap-1.5 text-[12px]">
            <input
              type="checkbox"
              checked={selected.has(l)}
              onChange={(ev) => {
                const next = new Set(selected);
                if (ev.target.checked) next.add(l);
                else next.delete(l);
                setSelected(next);
              }}
            />
            {LABEL_NAMES[l]}
          </label>
        ))}
      </div>
      <Button
        variant="primary"
        className="mt-2"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setError(null);
          try {
            await onSave(LABELS.filter((l) => selected.has(l)));
          } catch (e) {
            setError(codeOf(e));
          } finally {
            setBusy(false);
          }
        }}
      >
        Save labels
      </Button>
      {error && <p role="alert" className="mt-1 text-[12px] text-critical">{errorMessage(error)}</p>}
    </fieldset>
  );
}
