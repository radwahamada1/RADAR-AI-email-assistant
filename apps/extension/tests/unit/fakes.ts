import { vi } from "vitest";

import type { OpFn, RadarApi } from "../../src/sidepanel/api";
import type {
  DashboardView,
  EmailDetailView,
  EmailSummaryView,
  JobView,
  OpInput,
  OpName,
  OpOutput,
  PreferencesView,
  ProposalView,
  TaskView,
} from "../../src/shared/ops";
import type { AccountView, EmailView, UserView } from "../../src/shared/messages";
import type { StorageAreas } from "../../src/background/session";

export const USER: UserView = { id: "0190f0aa-0000-7000-8000-000000000001", email: "ada@example.com", display_name: "Ada" };

export function account(overrides: Partial<AccountView> = {}): AccountView {
  return {
    id: "0190f0aa-0000-7000-8000-0000000000a1",
    email: "ada@example.com",
    status: "active",
    sync_state: "idle",
    initial_sync_completed_at: "2026-11-26T10:00:00Z",
    last_synced_at: "2026-11-26T12:00:00Z",
    last_sync_error: null,
    email_count: 42,
    pending_jobs: 0,
    scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
    ...overrides,
  };
}

export function email(n: number, overrides: Partial<EmailView> = {}): EmailView {
  return {
    id: `0190f0aa-0000-7000-8000-${String(n).padStart(12, "0")}`,
    thread_id: "0190f0aa-0000-7000-8000-0000000000f1",
    from_name: `Sender ${n}`,
    from_address: `s${n}@example.com`,
    subject: `Subject ${n}`,
    snippet: `Snippet ${n}`,
    internal_date: "2026-11-26T09:00:00Z",
    is_unread: n % 2 === 0,
    labels: ["INBOX"],
    has_attachments: false,
    ...overrides,
  };
}

export function fakeApi(overrides: Partial<RadarApi> = {}): RadarApi {
  return {
    getBackendStatus: vi.fn(async () => "ready" as const),
    getSession: vi.fn(async () => null),
    connectGoogle: vi.fn(async () => USER),
    signOut: vi.fn(async () => undefined),
    getAccounts: vi.fn(async () => [account()]),
    syncNow: vi.fn(async () => undefined),
    disconnectAccount: vi.fn(async () => undefined),
    listEmails: vi.fn(async () => ({ items: [email(1), email(2)], nextCursor: null })),
    op: fakeOps(),
    ...overrides,
  };
}

/** In-memory chrome.storage areas. */
export function memoryAreas(): StorageAreas & { dump: () => Record<string, unknown> } {
  const make = () => {
    const data: Record<string, unknown> = {};
    const area = {
      data,
      get: vi.fn(async (keys: string | string[]) => {
        const list = Array.isArray(keys) ? keys : [keys];
        return Object.fromEntries(list.filter((k) => k in data).map((k) => [k, data[k]]));
      }),
      set: vi.fn(async (items: Record<string, unknown>) => {
        Object.assign(data, items);
      }),
      remove: vi.fn(async (keys: string | string[]) => {
        for (const k of Array.isArray(keys) ? keys : [keys]) Reflect.deleteProperty(data, k);
      }),
    };
    return area;
  };
  const session = make();
  const local = make();
  return {
    session: session as unknown as chrome.storage.StorageArea,
    local: local as unknown as chrome.storage.StorageArea,
    dump: () => ({ session: { ...session.data }, local: { ...local.data } }),
  };
}

export const jsonResponse = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

// --- Phase 5+ operation fakes -------------------------------------------------------------

export const uid = (n: number, prefix = "0190f0aa-0000-7000-8000-") => `${prefix}${String(n).padStart(12, "0")}`;

export function summary(n: number, overrides: Partial<EmailSummaryView> = {}): EmailSummaryView {
  return {
    ...email(n),
    categories: ["business"],
    uncertain_categories: [],
    priority_level: "medium",
    priority_score: 30,
    summary: `Summary ${n}`,
    action_required: false,
    urgent: false,
    important: false,
    insight_state: "done",
    ...overrides,
  };
}

export function detail(n: number, overrides: Partial<EmailDetailView> = {}): EmailDetailView {
  return {
    ...summary(n),
    to: [{ name: "Ada", address: "ada@example.com" }],
    cc: [],
    attachments: [],
    body_text: `Body of email ${n}`,
    body_truncated: false,
    label_scores: { business: 0.9 },
    priority_reasons: [{ factor: "deadline_soon", points: 20 }],
    labels_corrected: false,
    insight: {
      summary: `Insight summary ${n}`,
      purpose: "request",
      action_required: true,
      facts: [{ statement: "Report due Friday", kind: "explicit", evidence: "send the report by Friday" }],
      next_steps: ["Send the report"],
      people: [],
      model: "fake",
      created_at: "2026-11-26T09:00:00Z",
    },
    tasks: [],
    ...overrides,
  };
}

export function task(n: number, overrides: Partial<TaskView> = {}): TaskView {
  return {
    id: uid(n, "0190f0aa-0000-7000-8000-00000000a"),
    title: `Task ${n}`,
    description: null,
    status: "confirmed",
    priority: "medium",
    origin: "extracted",
    due_at: null,
    due_precision: "none",
    due_text: null,
    confidence: 0.9,
    evidence: null,
    source_email_id: null,
    source_subject: null,
    created_at: "2026-11-26T09:00:00Z",
    category: "other",
    remind_at: null,
    user_edited: false,
    ...overrides,
  };
}

export function job(n: number, overrides: Partial<JobView> = {}): JobView {
  return {
    id: uid(n, "0190f0aa-0000-7000-8000-00000000b"),
    company: `Company ${n}`,
    position: "Engineer",
    status: "applied",
    applied_on: "2026-11-20",
    next_interview_at: null,
    next_action: null,
    follow_up_on: null,
    last_activity_at: "2026-11-20T09:00:00Z",
    events: [],
    ...overrides,
  };
}

export function proposal(n: number, overrides: Partial<ProposalView> = {}): ProposalView {
  return {
    id: uid(n, "0190f0aa-0000-7000-8000-00000000c"),
    action_type: "create_draft",
    summary: "Draft reply",
    consequences: ["Saves a draft reply in your Gmail Drafts.", "Nothing is sent."],
    warnings: [],
    preview: { to: "priya@example.com", subject: "Re: Interview", body: "Tuesday works." },
    args_hash: "a".repeat(64),
    status: "pending",
    expires_at: "2026-11-26T10:00:00Z",
    result: null,
    error: null,
    ...overrides,
  };
}

export function dashboardData(overrides: Partial<DashboardView> = {}): DashboardView {
  return {
    important: [],
    overdue: [],
    due_today: [],
    due_soon: [],
    suggested_tasks: 0,
    open_tasks: 0,
    active_applications: 0,
    upcoming_interviews: [],
    pending_approvals: 0,
    unread_count: 0,
    ai_enabled: true,
    needs_attention: [],
    upcoming_events: [],
    unread_notifications: 0,
    ...overrides,
  };
}

export function preferencesData(overrides: Partial<PreferencesView> = {}): PreferencesView {
  return {
    ai_enabled: true,
    notifications_enabled: true,
    reply_tone: "professional",
    theme: "system",
    assistant_detail: "concise",
    auto_extract_tasks: true,
    auto_extract_events: true,
    auto_confirm_confidence: 0.85,
    important_min_priority: "high",
    low_priority_suggestions: true,
    notify_important_email: true,
    notify_new_tasks: true,
    notify_new_events: true,
    notify_suggestions: true,
    desktop_notifications: true,
    calendar_default_view: "month",
    calendar_auto_add: true,
    cleanup_enabled: false,
    cleanup_categories: ["promotions", "social", "updates"],
    cleanup_older_than_days: 30,
    cleanup_interval_days: 7,
    cleanup_last_run_at: null,
    ...overrides,
  };
}
let current: PreferencesView = preferencesData();

type Handlers = { [K in OpName]?: (input: OpInput<K>) => OpOutput<K> | Promise<OpOutput<K>> };

const DEFAULTS: Handlers = {
  dashboard: () => dashboardData(),
  capabilities: () => ({
    google: true,
    ai: true,
    ai_model: "fake",
    can_create_drafts: true,
    can_create_events: true,
    can_manage_inbox: false,
  }),
  emails: () => ({ items: [summary(1), summary(2)], next_cursor: null }),
  emailDetail: (input) => detail(Number(input.id.slice(-3)) || 1, { id: input.id }),
  correctLabels: () => null,
  analyzeEmail: () => ({ queued: true, reason: null }),
  tasks: () => ({ items: [] }),
  jobs: () => ({ items: [] }),
  preferences: () => preferencesData(),
  updatePreferences: (input) => {
    current = { ...current, ...(input.body as Partial<PreferencesView>) };
    return current;
  },
  notificationsUnread: () => ({ unread: 0 }),
  notificationCenter: () => ({ items: [], unread: 0 }),
  calendar: () => ({ entries: [], deadlines: [] }),
  cleanupPreview: () => ({
    enabled: false,
    categories: ["promotions", "social", "updates"],
    older_than_days: 30,
    candidates: 0,
    protected: 0,
    total_in_categories: 0,
    sample: [],
    can_manage_inbox: false,
    last_run_at: null,
    next_run_at: null,
  }),
  cleanupRuns: () => [],
  senderRules: () => [],
  pendingActions: () => ({ items: [] }),
  conversations: () => ({ items: [] }),
  deleteConversation: () => null,
};

/** A scriptable fake of every operation; records calls as [name, input]. */
export function fakeOps(handlers: Handlers = {}): OpFn & { calls: [OpName, unknown][] } {
  const calls: [OpName, unknown][] = [];
  current = preferencesData(); // each fake starts from default preferences
  const fn = (async (name: OpName, input: unknown) => {
    calls.push([name, input]);
    const handler = (handlers[name] ?? DEFAULTS[name]) as ((i: unknown) => unknown) | undefined;
    if (!handler) throw new Error(`fakeOps: no handler for ${name}`);
    return handler(input);
  }) as OpFn & { calls: [OpName, unknown][] };
  fn.calls = calls;
  return fn;
}
