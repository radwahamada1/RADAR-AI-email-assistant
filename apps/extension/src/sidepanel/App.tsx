import { useCallback, useEffect, useMemo, useState } from "react";

import { Header, NEXT_THEME } from "../components/Header";
import { TabBar, TABS, type TabId } from "../components/TabBar";
import { AccountStatus } from "../features/account/AccountStatus";
import { ConnectCard } from "../features/account/ConnectCard";
import { AssistantView } from "../features/assistant/AssistantView";
import { CalendarView } from "../features/calendar/CalendarView";
import { EmailDetail } from "../features/inbox/EmailDetail";
import { InboxView } from "../features/inbox/InboxView";
import { JobsView } from "../features/jobs/JobsView";
import { NotificationCenter, type NavigateTarget } from "../features/notifications/NotificationCenter";
import { PreferencesPanel } from "../features/settings/PreferencesPanel";
import { SettingsView } from "../features/settings/SettingsView";
import { TasksView } from "../features/tasks/TasksView";
import { TodayView } from "../features/today/TodayView";
import { useAccounts } from "../hooks/useAccounts";
import { useBackendStatus } from "../hooks/useBackendStatus";
import { useSession } from "../hooks/useSession";
import { isTheme, useTheme, type Theme } from "../hooks/useTheme";
import { defaultApi, type RadarApi } from "./api";

export { defaultApi, type RadarApi } from "./api";

const MODIFY = "https://www.googleapis.com/auth/gmail.modify";
const UNREAD_POLL_MS = 60_000;

export function App({ api = defaultApi }: { api?: RadarApi }) {
  const [tab, setTab] = useState<TabId>("today");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [openEmail, setOpenEmail] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [unread, setUnread] = useState(0);
  const [calendarView, setCalendarView] = useState<"month" | "week">("month");
  const backend = useBackendStatus(api.getBackendStatus);
  const sessionApi = useMemo(
    () => ({ getSession: api.getSession, connectGoogle: () => api.connectGoogle("base"), signOut: api.signOut }),
    [api],
  );
  const session = useSession(sessionApi);
  const signedIn = session.state.status === "signed_in";
  const { accounts, refresh } = useAccounts(api.getAccounts, session.expire, signedIn);
  const current = TABS.find((t) => t.id === tab) ?? TABS[0];
  const views = { op: api.op, onSignedOut: session.expire };
  const canManage = (accounts ?? []).some((a) => a.scopes.includes(MODIFY));

  const persistTheme = useCallback(
    async (theme: Theme) => {
      if (signedIn) await api.op("updatePreferences", { body: { theme } });
    },
    [api, signedIn],
  );
  const { theme, setTheme, adopt } = useTheme(undefined, persistTheme);

  // Signed in: adopt the server-side theme/calendar preference and start polling the unread count.
  useEffect(() => {
    if (!signedIn) return; // the header shows 0 while signed out
    let alive = true;
    void api
      .op("preferences", {})
      .then((p) => {
        if (!alive) return;
        if (isTheme(p.theme) && p.theme !== "system" && theme === "system") adopt(p.theme);
        setCalendarView(p.calendar_default_view);
      })
      .catch(() => undefined);
    const poll = () =>
      void api
        .op("notificationsUnread", {})
        .then((r) => alive && setUnread(r.unread))
        .catch(() => undefined);
    poll();
    const timer = setInterval(poll, UNREAD_POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [api, signedIn, refreshKey]);

  const syncNow = useCallback(async () => {
    await api.syncNow();
    await refresh();
    setRefreshKey((k) => k + 1);
  }, [api, refresh]);

  const disconnect = useCallback(
    async (accountId: string) => {
      await api.disconnectAccount(accountId);
      await refresh();
    },
    [api, refresh],
  );

  const enableAssistant = useCallback(async () => {
    await api.connectGoogle("assistant");
    await refresh();
  }, [api, refresh]);

  const enableInbox = useCallback(async () => {
    await api.connectGoogle("manage");
    await refresh();
  }, [api, refresh]);

  const openSettings = () => {
    setSettingsOpen(true);
    setNotificationsOpen(false);
    setOpenEmail(null);
  };
  const navigate = (target: NavigateTarget) => {
    setNotificationsOpen(false);
    setSettingsOpen(target.kind === "settings");
    if (target.kind === "email") setOpenEmail(target.id);
    else {
      setOpenEmail(null);
      if (target.kind === "tasks") setTab("tasks");
      if (target.kind === "calendar") setTab("calendar");
    }
  };

  const connectCard = (
    <ConnectCard
      connecting={session.state.status === "connecting"}
      error={session.state.status === "signed_out" ? session.state.error : undefined}
      onConnect={() => void session.connect()}
    />
  );

  let content: React.ReactNode;
  if (session.state.status === "loading") {
    content = <p className="py-8 text-center text-muted">Loading…</p>;
  } else if (settingsOpen) {
    content = (
      <SettingsView
        user={session.state.status === "signed_in" ? session.state.user : null}
        accounts={accounts ?? []}
        onDisconnect={disconnect}
        onSignOut={async () => {
          await session.signOut();
          setSettingsOpen(false);
        }}
      >
        {signedIn && (
          <PreferencesPanel
            {...views}
            accounts={accounts ?? []}
            onEnableAssistant={enableAssistant}
            onEnableInbox={enableInbox}
            theme={theme}
            onThemeChange={setTheme}
          />
        )}
      </SettingsView>
    );
  } else if (!signedIn) {
    content = connectCard;
  } else if (notificationsOpen) {
    content = <NotificationCenter {...views} onNavigate={navigate} onUnreadChange={setUnread} onNeedsPermission={openSettings} />;
  } else if (openEmail) {
    content = <EmailDetail key={openEmail} id={openEmail} {...views} onBack={() => setOpenEmail(null)} />;
  } else if (tab === "today") {
    const hasAccount = (accounts ?? []).length > 0;
    content = (
      <div className="space-y-4">
        <h1 className="text-[18px] font-medium">Today</h1>
        {(accounts ?? []).map((account) => (
          <AccountStatus key={account.id} account={account} onSync={syncNow} onReconnect={() => void session.connect()} />
        ))}
        {accounts?.length === 0 && connectCard}
        {hasAccount && (
          <TodayView
            {...views}
            refreshKey={refreshKey}
            onOpenEmail={setOpenEmail}
            onOpenAssistant={() => setTab("assistant")}
            onOpenCalendar={() => setTab("calendar")}
          />
        )}
      </div>
    );
  } else if (tab === "inbox") {
    content = (
      <InboxView {...views} onOpen={setOpenEmail} refreshKey={refreshKey} canManage={canManage} onNeedsPermission={openSettings} />
    );
  } else if (tab === "tasks") {
    content = <TasksView {...views} onOpenEmail={setOpenEmail} />;
  } else if (tab === "calendar") {
    content = <CalendarView key={calendarView} {...views} onOpenEmail={setOpenEmail} defaultMode={calendarView} />;
  } else if (tab === "jobs") {
    content = <JobsView {...views} />;
  } else {
    content = <AssistantView {...views} onNeedsPermission={openSettings} />;
  }

  return (
    <div className="flex h-full flex-col bg-canvas text-fg">
      <Header
        status={backend}
        settingsOpen={settingsOpen}
        onToggleSettings={() => {
          setNotificationsOpen(false);
          setSettingsOpen((open) => !open);
        }}
        theme={theme}
        onCycleTheme={() => setTheme(NEXT_THEME[theme])}
        unread={signedIn ? unread : 0}
        notificationsOpen={notificationsOpen}
        onToggleNotifications={
          signedIn
            ? () => {
                setSettingsOpen(false);
                setOpenEmail(null);
                setNotificationsOpen((open) => !open);
              }
            : undefined
        }
      />
      <main
        id={`panel-${current.id}`}
        role="tabpanel"
        aria-labelledby={`tab-${current.id}`}
        className="flex-1 overflow-y-auto px-4 py-4"
      >
        {content}
      </main>
      <TabBar
        active={tab}
        onChange={(id) => {
          setTab(id);
          setSettingsOpen(false);
          setNotificationsOpen(false);
          setOpenEmail(null);
        }}
      />
    </div>
  );
}
