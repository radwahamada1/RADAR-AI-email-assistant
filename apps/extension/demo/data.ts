/**
 * Fictional demo data for marketing screenshots (scripts: demo/capture.mjs). No real mailbox,
 * people or companies: every name is invented and every address is @example.com/.org/.edu.
 * Dates are relative to "now" so the screens always look current.
 */
import type { RadarApi } from "../src/sidepanel/api";
import type { AccountView, UserView } from "../src/shared/messages";
import type {
  CalendarEntryView,
  DashboardView,
  EmailDetailView,
  EmailSummaryView,
  JobView,
  NotificationView,
  OpInput,
  OpName,
  OpOutput,
  PreferencesView,
  ProposalView,
  TaskView,
} from "../src/shared/ops";

const now = new Date();
const at = (days: number, hour = 9, minute = 0) => {
  const d = new Date(now.getFullYear(), now.getMonth(), now.getDate() + days, hour, minute);
  return d.toISOString();
};
// Emails arrive during the working day: count back from today 11:40, or yesterday 17:40 before then.
const base = now.getHours() >= 12 ? new Date(now.getFullYear(), now.getMonth(), now.getDate(), 11, 40) : new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 17, 40);
const ago = (minutes: number) => new Date(base.getTime() - minutes * 60_000).toISOString();
const recent = (minutes: number) => new Date(now.getTime() - minutes * 60_000).toISOString();
const day = (days: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + days).toLocaleDateString("en-US", { month: "long", day: "numeric" });
const short = (days: number) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + days).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const REG = day(1); // registration closes tomorrow
const PAY = day(5);
const DENT = short(4);
const FLY = short(9);
const WEEKDAY = (days: number) =>
  new Date(now.getFullYear(), now.getMonth(), now.getDate() + days).toLocaleDateString("en-US", { weekday: "long" });
const IV = WEEKDAY(2); // interview day
const id = (prefix: string, n: number) => `0190f0aa-0000-7000-8000-${prefix}${String(n).padStart(12 - prefix.length, "0")}`;

export const USER: UserView = { id: id("u", 1), email: "maya.chen@example.com", display_name: "Maya Chen" };

const ACCOUNT: AccountView = {
  id: id("a", 1),
  email: "maya.chen@example.com",
  status: "active",
  sync_state: "idle",
  initial_sync_completed_at: ago(60 * 24 * 3),
  last_synced_at: new Date(now.getTime() - 2 * 60_000).toISOString(),
  last_sync_error: null,
  email_count: 1284,
  pending_jobs: 0,
  scopes: [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/calendar.events",
  ],
};

function mail(n: number, e: Partial<EmailSummaryView> & Pick<EmailSummaryView, "from_name" | "subject">): EmailSummaryView {
  return {
    id: id("e", n),
    thread_id: id("t", n),
    from_address: `${(e.from_name ?? "team").toLowerCase().replace(/[^a-z]+/g, ".")}@example.com`,
    snippet: null,
    internal_date: ago(n * 37),
    is_unread: false,
    labels: ["INBOX"],
    has_attachments: false,
    categories: [],
    uncertain_categories: [],
    priority_level: "medium",
    priority_score: 40,
    summary: null,
    action_required: false,
    urgent: false,
    important: false,
    insight_state: "done",
    ...e,
  } as EmailSummaryView;
}

const EMAILS: EmailSummaryView[] = [
  mail(1, {
    from_name: "Global AI Summit",
    subject: `Registration closes ${REG} — secure your seat`,
    summary: `Early registration for the Global AI Summit ends on ${REG}. Speaker list and agenda attached.`,
    is_unread: true,
    labels: ["INBOX", "UNREAD", "IMPORTANT"],
    categories: ["events"],
    priority_level: "critical",
    priority_score: 82,
    action_required: true,
    urgent: true,
    important: true,
    has_attachments: true,
  }),
  mail(2, {
    from_name: "Daniel Okafor",
    subject: "Interview — Senior ML Engineer, Northwind Labs",
    summary: `Northwind Labs invites you to a 45-minute technical interview on ${IV} at 3:00 PM. Please confirm the slot.`,
    is_unread: true,
    labels: ["INBOX", "UNREAD", "IMPORTANT"],
    categories: ["job_application"],
    priority_level: "high",
    priority_score: 74,
    action_required: true,
    important: true,
  }),
  mail(3, {
    from_name: "City University Bursar",
    subject: `Tuition payment due ${PAY}`,
    summary: `The spring tuition installment of $2,450 is due ${PAY}. Pay online to avoid a late fee.`,
    labels: ["INBOX", "CATEGORY_UPDATES"],
    categories: ["finance"],
    priority_level: "high",
    priority_score: 66,
    action_required: true,
    important: true,
  }),
  mail(4, {
    from_name: "Priya Raman",
    subject: "Q4 roadmap review — slides for Monday",
    summary: "Priya shared the Q4 roadmap deck and asks for your feedback on the analytics section before Monday's review.",
    is_unread: true,
    labels: ["INBOX", "UNREAD", "STARRED"],
    categories: ["business"],
    priority_level: "high",
    priority_score: 63,
    action_required: true,
    important: true,
    has_attachments: true,
  }),
  mail(5, {
    from_name: "Dr. Elena Ruiz",
    subject: `Appointment confirmed: ${DENT}, 10:30 AM`,
    summary: `Your dental check-up is confirmed for ${day(4)} at 10:30 AM at Harbor Dental, Suite 210.`,
    labels: ["INBOX"],
    categories: ["personal"],
    priority_level: "medium",
    priority_score: 44,
  }),
  mail(6, {
    from_name: "GitHub",
    subject: "[radar] Pull request #128 approved",
    summary: "Your pull request “Add calendar extraction” was approved and is ready to merge.",
    labels: ["INBOX", "CATEGORY_UPDATES"],
    categories: ["business"],
    priority_level: "medium",
    priority_score: 38,
  }),
  mail(7, {
    from_name: "Atlas Airways",
    subject: "Your trip to Lisbon: check-in opens tomorrow",
    summary: `Flight AT 214 to Lisbon departs ${FLY} at 7:40 AM. Online check-in opens 24 hours before departure.`,
    labels: ["INBOX", "CATEGORY_UPDATES"],
    categories: ["travel"],
    priority_level: "medium",
    priority_score: 41,
  }),
  mail(8, {
    from_name: "Product Weekly",
    subject: "5 ideas for better onboarding flows",
    summary: "This week's newsletter: onboarding patterns, a case study and three tools worth trying.",
    labels: ["INBOX", "CATEGORY_PROMOTIONS"],
    categories: ["newsletters"],
    priority_level: "low",
    priority_score: 12,
  }),
  mail(9, {
    from_name: "Urban Outfitters Co.",
    subject: "48 hours only: 30% off winter jackets",
    summary: null,
    snippet: "Stay warm in style — use code WINTER30 at checkout.",
    labels: ["INBOX", "CATEGORY_PROMOTIONS"],
    categories: ["promotions"],
    priority_level: "low",
    priority_score: 6,
  }),
];

function task(n: number, t: Partial<TaskView> & Pick<TaskView, "title">): TaskView {
  return {
    id: id("b", n),
    description: null,
    status: "confirmed",
    priority: "medium",
    origin: "extracted",
    due_at: null,
    due_precision: "none",
    due_text: null,
    confidence: 0.92,
    evidence: null,
    source_email_id: null,
    source_subject: null,
    created_at: recent(120),
    category: "other",
    remind_at: null,
    user_edited: false,
    ...t,
  };
}

const TASKS: TaskView[] = [
  task(1, {
    title: "Register for Global AI Summit",
    priority: "critical",
    due_at: at(1, 23, 59),
    due_precision: "date",
    due_text: REG,
    category: "registration",
    remind_at: at(0, 9),
    source_email_id: id("e", 1),
    source_subject: `Registration closes ${REG} — secure your seat`,
  }),
  task(2, {
    title: "Confirm interview slot with Northwind Labs",
    priority: "high",
    due_at: at(1, 17),
    due_precision: "datetime",
    due_text: "by tomorrow 5 PM",
    category: "meeting",
    remind_at: at(1, 9),
    source_email_id: id("e", 2),
    source_subject: "Interview — Senior ML Engineer, Northwind Labs",
  }),
  task(3, {
    title: "Pay spring tuition installment",
    priority: "high",
    due_at: at(5, 23, 59),
    due_precision: "date",
    due_text: PAY,
    category: "payment",
    remind_at: at(3, 9),
    source_email_id: id("e", 3),
    source_subject: `Tuition payment due ${PAY}`,
  }),
  task(4, {
    title: "Send feedback on the Q4 roadmap deck",
    status: "suggested",
    confidence: 0.71,
    due_at: at(3, 9),
    due_precision: "date",
    due_text: "before Monday",
    category: "follow_up",
    evidence: "Could you share your thoughts on the analytics section before Monday's review?",
    source_email_id: id("e", 4),
    source_subject: "Q4 roadmap review — slides for Monday",
  }),
  task(5, {
    title: "Upload signed offer documents",
    status: "suggested",
    confidence: 0.48,
    due_precision: "vague",
    due_text: "10/12",
    category: "document",
    evidence: "Please upload the signed documents by 10/12 so we can finalize onboarding.",
    source_subject: "Onboarding checklist",
  }),
];

function entry(n: number, e: Partial<CalendarEntryView> & Pick<CalendarEntryView, "title" | "starts_at">): CalendarEntryView {
  return {
    id: id("c", n),
    description: null,
    location: null,
    kind: "event",
    ends_at: null,
    all_day: false,
    status: "confirmed",
    origin: "rules",
    confidence: 0.88,
    evidence: null,
    source_email_id: null,
    source_subject: null,
    google_event_id: null,
    user_edited: false,
    ...e,
  };
}

const EVENTS: CalendarEntryView[] = [
  entry(1, {
    title: "Technical interview — Northwind Labs",
    kind: "interview",
    starts_at: at(2, 15),
    ends_at: at(2, 15, 45),
    location: "Online (Google Meet)",
    source_email_id: id("e", 2),
    source_subject: "Interview — Senior ML Engineer, Northwind Labs",
  }),
  entry(2, {
    title: "Dental check-up",
    kind: "appointment",
    starts_at: at(4, 10, 30),
    ends_at: at(4, 11, 30),
    location: "Harbor Dental, Suite 210",
    source_email_id: id("e", 5),
    source_subject: `Appointment confirmed: ${DENT}, 10:30 AM`,
  }),
  entry(3, {
    title: "Q4 roadmap review",
    kind: "meeting",
    starts_at: at(3, 11),
    ends_at: at(3, 12),
    location: "Room 4B",
    status: "suggested",
    confidence: 0.74,
    evidence: "Let's walk through the roadmap together on Monday at 11:00 in Room 4B.",
    source_email_id: id("e", 4),
    source_subject: "Q4 roadmap review — slides for Monday",
  }),
  entry(4, { title: "Design systems meetup", starts_at: at(8, 18, 30), ends_at: at(8, 20), location: "Hub Coworking" }),
  entry(5, { title: "Flight AT 214 to Lisbon", kind: "event", starts_at: at(9, 7, 40), ends_at: at(9, 10, 5), location: "Terminal 2" }),
  entry(6, { title: "Team offsite", starts_at: at(12, 9), all_day: true }),
];

const NOTIFICATIONS: NotificationView[] = [
  {
    id: id("f", 1),
    kind: "important_email",
    title: "Important email from Daniel Okafor",
    body: "Interview — Senior ML Engineer, Northwind Labs",
    ref_type: "email",
    ref_id: id("e", 2),
    created_at: recent(8),
    category: "email",
    read: false,
  },
  {
    id: id("f", 2),
    kind: "task_new",
    title: "New task",
    body: `Register for Global AI Summit — due ${REG}`,
    ref_type: "task",
    ref_id: id("b", 1),
    created_at: recent(26),
    category: "task",
    read: false,
  },
  {
    id: id("f", 3),
    kind: "event_new",
    title: "Added to your calendar",
    body: "Technical interview — Northwind Labs",
    ref_type: "calendar_entry",
    ref_id: id("c", 1),
    created_at: recent(27),
    category: "event",
    read: false,
  },
  {
    id: id("f", 4),
    kind: "archive_suggestion",
    title: "Inbox suggestion — needs your approval",
    body: "38 low-priority emails could be archived. Review before anything changes.",
    ref_type: "action_proposal",
    ref_id: id("p", 2),
    created_at: recent(95),
    category: "suggestion",
    read: false,
  },
  {
    id: id("f", 5),
    kind: "task_reminder",
    title: "Reminder",
    body: "Pay spring tuition installment — due in 5 days.",
    ref_type: "task",
    ref_id: id("b", 3),
    created_at: recent(60 * 20),
    category: "reminder",
    read: true,
  },
  {
    id: id("f", 6),
    kind: "cleanup_done",
    title: "Inbox cleanup finished",
    body: "Moved 126 old promotional emails to Gmail's Trash. You can undo this in Settings → Cleanup.",
    ref_type: "cleanup_run",
    ref_id: null,
    created_at: recent(60 * 26),
    category: "cleanup",
    read: true,
  },
];

const PROPOSALS: ProposalView[] = [
  {
    id: id("p", 2),
    action_type: "archive_emails",
    summary: "Archive 38 low-priority emails",
    consequences: [
      "Removes them from your Gmail Inbox. They stay in All Mail and can be moved back.",
      "Nothing is deleted. Starred, important and actionable emails are never included.",
    ],
    warnings: [],
    preview: {
      count: 38,
      reason: "Low priority, no action or deadline, older than 3 days",
      emails: [
        { from: "Product Weekly", subject: "5 ideas for better onboarding flows" },
        { from: "Urban Outfitters Co.", subject: "48 hours only: 30% off winter jackets" },
        { from: "Streamly", subject: "New this week on Streamly" },
      ],
    },
    args_hash: "b".repeat(64),
    status: "pending",
    expires_at: at(6),
    result: null,
    error: null,
  },
];

const JOBS: JobView[] = [
  {
    id: id("j", 1),
    company: "Northwind Labs",
    position: "Senior ML Engineer",
    status: "interviewing",
    applied_on: at(-12).slice(0, 10),
    next_interview_at: at(2, 15),
    next_action: "Prepare for the interview",
    follow_up_on: null,
    last_activity_at: ago(37),
    events: [],
  },
  {
    id: id("j", 2),
    company: "Contoso Analytics",
    position: "Data Scientist",
    status: "assessment",
    applied_on: at(-8).slice(0, 10),
    next_interview_at: null,
    next_action: "Complete the assessment",
    follow_up_on: null,
    last_activity_at: ago(60 * 30),
    events: [],
  },
  {
    id: id("j", 3),
    company: "Fabrikam Health",
    position: "ML Platform Engineer",
    status: "applied",
    applied_on: at(-3).slice(0, 10),
    next_interview_at: null,
    next_action: "Wait for a reply; follow up in 7 days",
    follow_up_on: at(4).slice(0, 10),
    last_activity_at: ago(60 * 72),
    events: [],
  },
];

const PREFS = (theme: PreferencesView["theme"]): PreferencesView => ({
  ai_enabled: true,
  notifications_enabled: true,
  reply_tone: "professional",
  theme,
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
  cleanup_enabled: true,
  cleanup_categories: ["promotions", "social"],
  cleanup_older_than_days: 30,
  cleanup_interval_days: 7,
  cleanup_last_run_at: ago(60 * 26),
});

function detail(e: EmailSummaryView): EmailDetailView {
  const interview = e.id === id("e", 2);
  return {
    ...e,
    to: [{ name: "Maya Chen", address: "maya.chen@example.com" }],
    cc: [],
    attachments: e.has_attachments ? [{ filename: "agenda.pdf", mime_type: "application/pdf", size: 482_113 }] : [],
    body_text: interview
      ? `Hi Maya,\n\nThank you for applying for the Senior ML Engineer role at Northwind Labs. We'd love to invite you to a 45-minute technical interview on ${IV} at 3:00 PM (Google Meet).\n\nCould you please confirm the slot by tomorrow 5 PM? If it doesn't work, reply with two alternatives.\n\nBest,\nDaniel Okafor\nTalent Partner, Northwind Labs`
      : (e.summary ?? ""),
    body_truncated: false,
    label_scores: { job_application: 0.97 },
    priority_reasons: [
      { factor: "Marked important by Gmail", points: 12 },
      { factor: "Category: job application", points: 18 },
      { factor: "Asks you to do something", points: 15 },
      { factor: "Due within 24 hours", points: 25 },
    ],
    labels_corrected: false,
    insight: interview
      ? {
          summary: `Northwind Labs invites you to a 45-minute technical interview on ${IV} at 3:00 PM and asks you to confirm by tomorrow 5 PM.`,
          purpose: "interview scheduling",
          action_required: true,
          facts: [
            { statement: "The interview lasts 45 minutes", kind: "explicit", evidence: "a 45-minute technical interview" },
            { statement: `It takes place on Google Meet, ${IV} at 3:00 PM`, kind: "explicit", evidence: `on ${IV} at 3:00 PM (Google Meet)` },
            { statement: "Confirmation is needed by tomorrow 5 PM", kind: "explicit", evidence: "confirm the slot by tomorrow 5 PM" },
          ],
          next_steps: [`Confirm the ${IV} 3:00 PM slot`, "Prepare examples of ML systems you shipped"],
          people: [{ name: "Daniel Okafor", role: "Talent Partner", organization: "Northwind Labs" }],
          model: "claude",
          created_at: recent(30),
        }
      : null,
    tasks: interview ? [TASKS[1] as TaskView] : [],
  };
}

const DASHBOARD = (): DashboardView => ({
  needs_attention: EMAILS.filter((e) => e.action_required).slice(0, 3),
  upcoming_events: EVENTS.slice(0, 3).sort((a, b) => a.starts_at.localeCompare(b.starts_at)),
  unread_notifications: 4,
  important: EMAILS.filter((e) => e.important),
  overdue: [],
  due_today: [TASKS[0] as TaskView],
  due_soon: [TASKS[1] as TaskView, TASKS[2] as TaskView],
  suggested_tasks: 2,
  open_tasks: 5,
  active_applications: 3,
  upcoming_interviews: [],
  pending_approvals: 1,
  unread_count: 12,
  ai_enabled: true,
});

const ASSISTANT_REPLY =
  "Here's what needs your attention today:\n\n" +
  `1. Register for the Global AI Summit — registration closes tomorrow (${REG}).\n` +
  `2. Confirm your Northwind Labs interview — ${IV} 3:00 PM; they need an answer by tomorrow 5 PM.\n` +
  `3. Tuition payment — $2,450 due ${PAY}.\n\n` +
  "I've prepared a short reply confirming the interview slot. Review it below — nothing is sent until you approve, and it is saved as a Gmail draft.";

const DRAFT: ProposalView = {
  id: id("p", 1),
  action_type: "create_draft",
  summary: "Draft reply to Daniel Okafor",
  consequences: ["Saves a draft reply to daniel.okafor@example.com in your Gmail Drafts.", "Nothing is sent. You can edit and send it yourself from Gmail."],
  warnings: [],
  preview: {
    to: "daniel.okafor@example.com",
    subject: "Re: Interview — Senior ML Engineer, Northwind Labs",
    body: `Hi Daniel,\n\nThank you for the invitation — ${IV} at 3:00 PM works well for me. I look forward to speaking with the team.\n\nBest regards,\nMaya`,
  },
  args_hash: "a".repeat(64),
  status: "pending",
  expires_at: at(1),
  result: null,
  error: null,
};

type Handler<K extends OpName> = (input: OpInput<K>) => OpOutput<K>;
type Handlers = { [K in OpName]?: Handler<K> };

export function demoApi(theme: PreferencesView["theme"]): RadarApi {
  const handlers: Handlers = {
    dashboard: DASHBOARD,
    capabilities: () => ({ google: true, ai: true, ai_model: "claude", can_create_drafts: true, can_create_events: true, can_manage_inbox: true }),
    emails: (input) => {
      const q = input.query;
      let items = EMAILS;
      if (q.important) items = items.filter((e) => e.important);
      if (q.urgent) items = items.filter((e) => e.urgent);
      if (q.action_required) items = items.filter((e) => e.action_required);
      return { items, next_cursor: null };
    },
    emailDetail: (input) => detail(EMAILS.find((e) => e.id === input.id) ?? (EMAILS[1] as EmailSummaryView)),
    tasks: () => ({ items: TASKS }),
    jobs: () => ({ items: JOBS }),
    calendar: () => ({ entries: EVENTS, deadlines: TASKS.filter((t) => t.due_precision === "date" || t.due_precision === "datetime") }),
    notificationCenter: () => ({ items: NOTIFICATIONS, unread: 4 }),
    notificationsUnread: () => ({ unread: 4 }),
    pendingActions: () => ({ items: PROPOSALS }),
    preferences: () => PREFS(theme),
    updatePreferences: (input) => ({ ...PREFS(theme), ...(input.body as Partial<PreferencesView>) }),
    senderRules: () => [
      { id: id("r", 1), pattern: "@northwind.example.com", effect: "important" },
      { id: id("r", 2), pattern: "priya.raman@example.com", effect: "important" },
    ],
    cleanupPreview: () => ({
      enabled: true,
      categories: ["promotions", "social"],
      older_than_days: 30,
      candidates: 214,
      protected: 9,
      total_in_categories: 223,
      sample: [],
      can_manage_inbox: true,
      last_run_at: ago(60 * 26),
      next_run_at: at(6, 3),
    }),
    cleanupRuns: () => [
      {
        id: id("d", 1),
        trigger: "scheduled",
        status: "completed",
        categories: ["promotions", "social"],
        older_than_days: 30,
        candidates: 126,
        trashed: 126,
        protected: 7,
        error: null,
        started_at: ago(60 * 26),
        finished_at: ago(60 * 26 - 1),
        undone_at: null,
        can_undo: true,
      },
    ],
    conversations: () => ({ items: [] }),
    assistantSend: () => ({
      conversation_id: id("q", 1),
      message: {
        id: id("m", 2),
        role: "assistant",
        content: ASSISTANT_REPLY,
        created_at: new Date().toISOString(),
        email_ids: [id("e", 1), id("e", 2)],
        proposals: [DRAFT],
      },
    }),
    // Changes stay in this page only, so the website demo's buttons work. Nothing reaches Gmail.
    updateTask: (input) => {
      const t = TASKS.find((x) => x.id === input.id) as TaskView;
      Object.assign(t, input.body);
      return t;
    },
    createTask: (input) => {
      const t = { ...(TASKS[0] as TaskView), id: id("t", 900 + TASKS.length), status: "confirmed", source: "manual", email_id: null, ...(input.body as Partial<TaskView>) } as TaskView;
      TASKS.unshift(t);
      return t;
    },
    deleteTask: (input) => {
      const i = TASKS.findIndex((x) => x.id === input.id);
      if (i >= 0) TASKS.splice(i, 1);
      return null;
    },
    updateJob: (input) => {
      const j = JOBS.find((x) => x.id === input.id) as JobView;
      Object.assign(j, input.body);
      return j;
    },
    approveAction: (input) => ({ ...(PROPOSALS.find((p) => p.id === input.id) ?? DRAFT), status: "executed", result: { demo: true } }),
    rejectAction: (input) => ({ ...(PROPOSALS.find((p) => p.id === input.id) ?? DRAFT), status: "rejected" }),
    correctLabels: () => null,
    analyzeEmail: () => ({ queued: true, reason: null }),
    markNotificationsRead: () => null,
    dismissNotifications: () => null,
  };

  return {
    getBackendStatus: async () => "ready",
    getSession: async () => USER,
    connectGoogle: async () => USER,
    signOut: async () => undefined,
    getAccounts: async () => [ACCOUNT],
    syncNow: async () => undefined,
    disconnectAccount: async () => undefined,
    listEmails: async () => ({ items: [], nextCursor: null }),
    op: (async (name: OpName, input: unknown) => {
      const h = handlers[name] as ((i: unknown) => unknown) | undefined;
      // A short delay makes the assistant's "thinking" state realistic.
      if (name === "assistantSend") await new Promise((r) => setTimeout(r, 300));
      if (!h) return null;
      return h(input);
    }) as RadarApi["op"],
  };
}
