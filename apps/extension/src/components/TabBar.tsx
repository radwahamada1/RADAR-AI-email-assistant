import { Briefcase, CalendarDays, Inbox, LayoutDashboard, ListChecks, Sparkles, type LucideIcon } from "lucide-react";
import type { KeyboardEvent } from "react";

export type TabId = "today" | "inbox" | "tasks" | "calendar" | "jobs" | "assistant";

export interface TabSpec {
  id: TabId;
  label: string;
  icon: LucideIcon;
}

export const TABS: readonly [TabSpec, ...TabSpec[]] = [
  { id: "today", label: "Today", icon: LayoutDashboard },
  { id: "inbox", label: "Inbox", icon: Inbox },
  { id: "tasks", label: "Tasks", icon: ListChecks },
  { id: "calendar", label: "Calendar", icon: CalendarDays },
  { id: "jobs", label: "Jobs", icon: Briefcase },
  { id: "assistant", label: "Assistant", icon: Sparkles },
];

export function TabBar({ active, onChange }: { active: TabId; onChange: (id: TabId) => void }) {
  // WAI-ARIA tabs pattern: arrow keys move between tabs.
  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    const index = TABS.findIndex((t) => t.id === active);
    const delta = event.key === "ArrowRight" ? 1 : -1;
    const next = TABS[(index + delta + TABS.length) % TABS.length];
    if (next) {
      onChange(next.id);
      document.getElementById(`tab-${next.id}`)?.focus();
    }
  };

  return (
    <nav className="border-t border-border bg-bg">
      <div role="tablist" aria-label="RADAR sections" className="grid grid-cols-6" onKeyDown={onKeyDown}>
        {TABS.map(({ id, label, icon: Icon }) => {
          const selected = id === active;
          return (
            <button
              key={id}
              id={`tab-${id}`}
              type="button"
              role="tab"
              aria-selected={selected}
              aria-controls={`panel-${id}`}
              tabIndex={selected ? 0 : -1}
              onClick={() => onChange(id)}
              className={`flex flex-col items-center gap-0.5 py-1.5 text-[10.5px] font-medium transition-colors duration-150 ${
                selected ? "text-fg" : "text-muted hover:text-fg"
              }`}
            >
              {/* Material 3 navigation bar: the active icon sits in a tonal pill. */}
              <span
                className={`flex h-7 w-12 items-center justify-center rounded-full transition-colors ${
                  selected ? "bg-signal-soft text-ink" : ""
                }`}
              >
                <Icon aria-hidden="true" size={18} strokeWidth={selected ? 2.1 : 1.75} />
              </span>
              {label}
            </button>
          );
        })}
      </div>
    </nav>
  );
}
