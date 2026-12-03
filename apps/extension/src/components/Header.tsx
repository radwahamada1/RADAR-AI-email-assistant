import { ArrowLeft, Bell, Moon, Settings, Sun, SunMoon } from "lucide-react";
import type { ReactNode } from "react";

import type { StatusState } from "../hooks/useBackendStatus";
import type { Theme } from "../hooks/useTheme";

const STATUS_COPY: Record<StatusState, { label: string; dot: string }> = {
  checking: { label: "Connecting…", dot: "bg-low" },
  ready: { label: "Connected", dot: "bg-success" },
  not_ready: { label: "Backend starting", dot: "bg-medium" },
  offline: { label: "Backend offline", dot: "bg-critical" },
};

export const NEXT_THEME: Record<Theme, Theme> = { system: "light", light: "dark", dark: "system" };
const THEME_LABEL: Record<Theme, string> = { system: "System theme", light: "Light theme", dark: "Dark theme" };

function IconButton({
  label,
  onClick,
  pressed,
  children,
}: {
  label: string;
  onClick: () => void;
  pressed?: boolean;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      aria-pressed={pressed}
      className={`relative rounded-full p-1.5 transition-colors ${
        pressed ? "bg-signal-soft text-ink" : "text-muted hover:bg-surface hover:text-fg"
      }`}
    >
      {children}
    </button>
  );
}

export function Header({
  status,
  settingsOpen,
  onToggleSettings,
  theme = "system",
  onCycleTheme,
  unread = 0,
  notificationsOpen = false,
  onToggleNotifications,
}: {
  status: StatusState;
  settingsOpen: boolean;
  onToggleSettings: () => void;
  theme?: Theme;
  onCycleTheme?: () => void;
  unread?: number;
  notificationsOpen?: boolean;
  onToggleNotifications?: (() => void) | undefined;
}) {
  const copy = STATUS_COPY[status];
  const ThemeIcon = theme === "dark" ? Moon : theme === "light" ? Sun : SunMoon;
  return (
    <header className="flex items-center justify-between border-b border-border bg-bg px-3 py-2">
      <div className="flex min-w-0 items-center gap-2">
        <img src="/brand/radar-mark.svg" alt="" width={24} height={24} className="h-6 w-6" />
        <span className="text-[16px] font-medium tracking-[0.04em] text-fg">RADAR</span>
        <div
          role="status"
          aria-live="polite"
          aria-label="Backend status"
          className="ml-1 flex items-center gap-1.5 truncate text-[11px] text-muted"
        >
          <span aria-hidden="true" className={`h-2 w-2 shrink-0 rounded-full ${copy.dot}`} />
          {copy.label}
        </div>
      </div>
      <div className="flex items-center gap-0.5">
        {onCycleTheme && (
          <IconButton label={`${THEME_LABEL[theme]} — change theme`} onClick={onCycleTheme}>
            <ThemeIcon aria-hidden size={18} />
          </IconButton>
        )}
        {onToggleNotifications && (
          <IconButton
            label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
            onClick={onToggleNotifications}
            pressed={notificationsOpen}
          >
            <Bell aria-hidden size={18} />
            {unread > 0 && (
              <span
                aria-hidden="true"
                className="absolute -right-0.5 -top-0.5 min-w-4 rounded-full bg-critical px-1 text-center text-[10px] font-semibold leading-4 text-on-signal"
              >
                {unread > 99 ? "99+" : unread}
              </span>
            )}
          </IconButton>
        )}
        <IconButton label={settingsOpen ? "Back" : "Settings"} onClick={onToggleSettings} pressed={settingsOpen}>
          {settingsOpen ? <ArrowLeft aria-hidden size={18} /> : <Settings aria-hidden size={18} />}
        </IconButton>
      </div>
    </header>
  );
}
