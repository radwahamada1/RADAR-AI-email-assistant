import { Lock, Mail, ShieldCheck, Trash2 } from "lucide-react";

import { Button } from "../../components/ui/Button";
import { errorMessage } from "../../utils/format";

export function ConnectCard({
  connecting,
  error,
  onConnect,
}: {
  connecting: boolean;
  error?: string | undefined;
  onConnect: () => void;
}) {
  return (
    <section aria-labelledby="connect-title" className="rounded-[var(--radius-card)] border border-border bg-surface p-4">
      <h2 id="connect-title" className="text-[15px] font-semibold">
        Connect your Gmail
      </h2>
      <p className="mt-1 text-muted">RADAR reads your recent email to find what needs your attention.</p>
      <ul className="mt-3 space-y-2 text-[12px] text-muted">
        <li className="flex gap-2">
          <Lock aria-hidden size={14} className="mt-0.5 shrink-0" /> Read-only access. RADAR can't send, delete or change email.
        </li>
        <li className="flex gap-2">
          <ShieldCheck aria-hidden size={14} className="mt-0.5 shrink-0" /> Full email bodies aren't stored, only details like sender, subject and Gmail's short preview.
        </li>
        <li className="flex gap-2">
          <Trash2 aria-hidden size={14} className="mt-0.5 shrink-0" /> Disconnect any time; RADAR deletes its copy of your data.
        </li>
      </ul>
      {error && (
        <p role="alert" className="mt-3 rounded-[var(--radius-control)] bg-bg px-3 py-2 text-[12px] text-critical">
          {errorMessage(error)}
        </p>
      )}
      <Button variant="primary" className="mt-4 w-full" onClick={onConnect} disabled={connecting} icon={<Mail aria-hidden size={15} />}>
        {connecting ? "Waiting for Google…" : "Connect Gmail"}
      </Button>
    </section>
  );
}
