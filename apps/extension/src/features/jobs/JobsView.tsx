import { useCallback, useState } from "react";

import { Card, Empty, ErrorState, Loading } from "../../components/ui/Bits";
import { codeOf, useLoad } from "../../hooks/useLoad";
import type { ViewProps } from "../../sidepanel/api";
import type { JobView } from "../../shared/ops";
import { errorMessage, shortDate } from "../../utils/format";

const STAGES: JobView["status"][] = ["applied", "assessment", "interviewing", "offer", "rejected", "withdrawn"];
const STAGE_NAMES: Record<JobView["status"], string> = {
  applied: "Applied",
  assessment: "Assessment",
  interviewing: "Interviewing",
  offer: "Offer",
  rejected: "Rejected",
  withdrawn: "Withdrawn",
};

/** Job application tracker built from application emails. */
export function JobsView({ op, onSignedOut }: ViewProps) {
  const load = useCallback(() => op("jobs", {}), [op]);
  const { state, reload, set } = useLoad(load, onSignedOut);
  const [error, setError] = useState<string | null>(null);

  if (state.status === "loading") return <Loading what="applications" />;
  if (state.status === "error") return <ErrorState code={state.code} onRetry={reload} />;
  const items = state.data.items;
  const active = items.filter((j) => !["rejected", "withdrawn"].includes(j.status)).length;

  const changeStatus = async (job: JobView, status: JobView["status"]) => {
    setError(null);
    try {
      const updated = await op("updateJob", { id: job.id, body: { status } });
      set({ items: items.map((j) => (j.id === job.id ? updated : j)) });
    } catch (e) {
      setError(codeOf(e));
    }
  };

  return (
    <section aria-labelledby="jobs-title" className="space-y-3">
      <div className="flex items-baseline justify-between">
        <h1 id="jobs-title" className="text-[18px] font-semibold">
          Job applications
        </h1>
        <p className="text-[12px] text-muted">{active} active</p>
      </div>
      {error && <p role="alert" className="text-[12px] text-critical">{errorMessage(error)}</p>}
      {items.length === 0 ? (
        <Empty>No applications yet. RADAR tracks them automatically from confirmation, interview and offer emails.</Empty>
      ) : (
        <ul className="space-y-2">
          {items.map((job) => (
            <li key={job.id}>
              <Card>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <p className="font-semibold">{job.company}</p>
                    {job.position && <p className="truncate text-[12px] text-muted">{job.position}</p>}
                  </div>
                  <label className="sr-only" htmlFor={`stage-${job.id}`}>
                    Status for {job.company}
                  </label>
                  <select
                    id={`stage-${job.id}`}
                    value={job.status}
                    onChange={(e) => void changeStatus(job, e.target.value as JobView["status"])}
                    className="rounded-[var(--radius-control)] border border-border bg-bg px-1.5 py-0.5 text-[12px]"
                  >
                    {STAGES.map((s) => (
                      <option key={s} value={s}>
                        {STAGE_NAMES[s]}
                      </option>
                    ))}
                  </select>
                </div>
                <dl className="mt-2 grid grid-cols-2 gap-x-2 gap-y-0.5 text-[12px]">
                  {job.applied_on && (
                    <>
                      <dt className="text-muted">Applied</dt>
                      <dd>{shortDate(job.applied_on)}</dd>
                    </>
                  )}
                  {job.next_interview_at && (
                    <>
                      <dt className="text-muted">Interview</dt>
                      <dd className="font-medium">{new Date(job.next_interview_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</dd>
                    </>
                  )}
                  {job.next_action && (
                    <>
                      <dt className="text-muted">Next</dt>
                      <dd>{job.next_action}</dd>
                    </>
                  )}
                  {job.last_activity_at && (
                    <>
                      <dt className="text-muted">Last update</dt>
                      <dd>{shortDate(job.last_activity_at)}</dd>
                    </>
                  )}
                </dl>
                {job.events.length > 1 && (
                  <ol aria-label="History" className="mt-2 flex flex-wrap gap-1 text-[11px] text-muted">
                    {job.events.map((ev, i) => (
                      <li key={i}>
                        {i > 0 && "→ "}
                        {STAGE_NAMES[ev.stage as JobView["status"]] ?? ev.stage}
                      </li>
                    ))}
                  </ol>
                )}
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
