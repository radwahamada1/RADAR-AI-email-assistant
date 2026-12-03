import { LogOut, Unplug } from "lucide-react";
import { useState, type ReactNode } from "react";

import { Button } from "../../components/ui/Button";
import { RuntimeError } from "../../services/runtime";
import type { AccountView, UserView } from "../../shared/messages";
import { errorMessage } from "../../utils/format";

export function SettingsView({
  user,
  accounts,
  onDisconnect,
  onSignOut,
  children,
}: {
  user: UserView | null;
  accounts: AccountView[];
  onDisconnect: (accountId: string) => Promise<void>;
  onSignOut: () => Promise<void>;
  children?: ReactNode;
}) {
  const [confirming, setConfirming] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const disconnect = async (accountId: string) => {
    setBusy(true);
    setError(null);
    try {
      await onDisconnect(accountId);
      setConfirming(null);
    } catch (e) {
      setError(e instanceof RuntimeError ? e.code : "internal_error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="settings-title" className="space-y-5">
      <h1 id="settings-title" className="text-[18px] font-semibold">
        Settings
      </h1>

      <div>
        <h2 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Connected accounts</h2>
        {accounts.length === 0 && <p className="mt-2 text-muted">No account connected.</p>}
        <ul className="mt-2 space-y-2">
          {accounts.map((account) => (
            <li key={account.id} className="rounded-[var(--radius-card)] border border-border p-3">
              <p className="font-medium">{account.email}</p>
              <p className="text-[12px] text-muted">
                {account.scopes.includes("https://www.googleapis.com/auth/gmail.compose") ? "Gmail · read + drafts" : "Gmail · read-only"}
                {account.scopes.includes("https://www.googleapis.com/auth/calendar.events") && " · Calendar events"}
              </p>
              {confirming === account.id ? (
                <div role="alertdialog" aria-labelledby={`confirm-${account.id}`} className="mt-3 space-y-2">
                  <p id={`confirm-${account.id}`} className="text-[12px]">
                    Disconnect this account? RADAR revokes its Google access and deletes its copy of your email data.
                  </p>
                  <div className="flex gap-2">
                    <Button onClick={() => setConfirming(null)} disabled={busy}>
                      Cancel
                    </Button>
                    <Button variant="danger" onClick={() => void disconnect(account.id)} disabled={busy}>
                      {busy ? "Disconnecting…" : "Disconnect"}
                    </Button>
                  </div>
                </div>
              ) : (
                <Button className="mt-3" onClick={() => setConfirming(account.id)} icon={<Unplug aria-hidden size={14} />}>
                  Disconnect
                </Button>
              )}
            </li>
          ))}
        </ul>
        {error && (
          <p role="alert" className="mt-2 text-[12px] text-critical">
            {errorMessage(error)}
          </p>
        )}
      </div>

      {children}

      <div>
        <h2 className="text-[12px] font-semibold uppercase tracking-wide text-muted">Session</h2>
        {user && <p className="mt-2 text-muted">Signed in as {user.email}</p>}
        <Button className="mt-2" onClick={() => void onSignOut()} icon={<LogOut aria-hidden size={14} />}>
          Sign out of RADAR
        </Button>
      </div>
    </section>
  );
}
