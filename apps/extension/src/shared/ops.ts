/**
 * Allowlisted backend operations available to the side panel (Phase 5+).
 *
 * The UI sends `{type: "radar/op", op, input}`. The service worker accepts only names listed
 * here, validates `input` against the op's schema, maps it to a fixed backend route (path
 * parameters must be UUIDs), and validates the backend's response against `output` before
 * returning it. The UI validates the same `output` schema again on receipt.
 */
import { z } from "zod";

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
export const uuid = z.string().regex(UUID_RE);
const str = (max: number) => z.string().max(max);
const nstr = (max: number) => z.string().max(max).nullable();
const iso = z.string().max(64);

export const LABELS = [
  "business",
  "customer_support",
  "events",
  "finance",
  "job_application",
  "newsletters",
  "personal",
  "promotions",
  "reminders",
  "security_account",
  "travel",
] as const;
export const labelSchema = z.enum(LABELS);
export const PRIORITIES = ["critical", "high", "medium", "low"] as const;
const priority = z.enum(PRIORITIES);

// --- output schemas -----------------------------------------------------------------------

export const emailSummary = z.object({
  id: uuid,
  thread_id: uuid,
  from_name: nstr(2000),
  from_address: nstr(320),
  subject: nstr(2000),
  snippet: nstr(1000),
  internal_date: iso,
  is_unread: z.boolean(),
  labels: z.array(str(200)).max(200),
  has_attachments: z.boolean(),
  categories: z.array(str(40)).max(20),
  uncertain_categories: z.array(str(40)).max(20),
  priority_level: nstr(16),
  priority_score: z.number().int().nullable(),
  summary: nstr(2000),
  action_required: z.boolean(),
  urgent: z.boolean().default(false),
  important: z.boolean().default(false),
  insight_state: str(16),
});

export const TASK_CATEGORIES = [
  "registration",
  "application",
  "assignment",
  "payment",
  "document",
  "event",
  "meeting",
  "follow_up",
  "action",
  "other",
] as const;
export const taskCategory = z.enum(TASK_CATEGORIES);

export const task = z.object({
  id: uuid,
  title: str(500),
  description: nstr(2000),
  status: z.enum(["suggested", "confirmed", "done", "dismissed"]),
  priority: str(16),
  origin: str(16),
  due_at: iso.nullable(),
  due_precision: z.enum(["datetime", "date", "week", "vague", "none"]),
  due_text: nstr(300),
  confidence: z.number().nullable(),
  evidence: nstr(2000),
  source_email_id: uuid.nullable(),
  source_subject: nstr(2000),
  created_at: iso,
  category: str(32).default("other"),
  remind_at: iso.nullable().default(null),
  user_edited: z.boolean().default(false),
});

export const calendarEntry = z.object({
  id: uuid,
  title: str(500),
  description: nstr(2000),
  location: nstr(500),
  kind: z.enum(["event", "meeting", "appointment", "interview"]),
  starts_at: iso,
  ends_at: iso.nullable(),
  all_day: z.boolean(),
  status: z.enum(["suggested", "confirmed", "dismissed"]),
  origin: str(16),
  confidence: z.number().nullable(),
  evidence: nstr(2000),
  source_email_id: uuid.nullable(),
  source_subject: nstr(2000),
  google_event_id: nstr(200),
  user_edited: z.boolean(),
});

export const notificationItem = z.object({
  id: uuid,
  kind: str(32),
  title: str(200),
  body: str(500),
  ref_type: nstr(32),
  ref_id: nstr(64),
  created_at: iso,
  category: z.enum(["reminder", "email", "task", "event", "suggestion", "cleanup", "system"]),
  read: z.boolean(),
});

export const cleanupRun = z.object({
  id: uuid,
  trigger: z.enum(["scheduled", "manual"]),
  status: z.enum(["running", "completed", "failed", "undone"]),
  categories: z.array(str(20)).max(5),
  older_than_days: z.number().int(),
  candidates: z.number().int(),
  trashed: z.number().int(),
  protected: z.number().int(),
  error: nstr(500),
  started_at: iso,
  finished_at: iso.nullable(),
  undone_at: iso.nullable(),
  can_undo: z.boolean(),
});

export const cleanupPreview = z.object({
  enabled: z.boolean(),
  categories: z.array(str(20)).max(5),
  older_than_days: z.number().int(),
  candidates: z.number().int(),
  protected: z.number().int(),
  total_in_categories: z.number().int(),
  sample: z
    .array(
      z.object({
        id: uuid,
        from_name: nstr(2000),
        from_address: nstr(320),
        subject: nstr(2000),
        internal_date: iso,
        category: str(20),
      }),
    )
    .max(50),
  can_manage_inbox: z.boolean(),
  last_run_at: iso.nullable(),
  next_run_at: iso.nullable(),
});

export const BULK_ACTIONS = [
  "mark_read",
  "mark_unread",
  "mark_important",
  "mark_not_important",
  "archive",
  "move_to_inbox",
  "trash",
  "untrash",
  "add_label",
  "remove_label",
  "dismiss_suggestions",
] as const;
export const GMAIL_CATEGORIES = ["primary", "promotions", "social", "updates", "forums"] as const;
const gmailCategory = z.enum(GMAIL_CATEGORIES);

export const jobStatus = z.enum(["applied", "assessment", "interviewing", "offer", "rejected", "withdrawn"]);
export const job = z.object({
  id: uuid,
  company: str(300),
  position: nstr(300),
  status: jobStatus,
  applied_on: iso.nullable(),
  next_interview_at: iso.nullable(),
  next_action: nstr(300),
  follow_up_on: iso.nullable(),
  last_activity_at: iso.nullable(),
  events: z
    .array(z.object({ stage: str(16), occurred_at: iso, note: nstr(500), source_email_id: uuid.nullable() }))
    .max(200),
});

const fact = z.object({ statement: str(1000), kind: str(16), evidence: str(1000) });

export const emailDetail = emailSummary.extend({
  to: z.array(z.object({ name: nstr(500), address: str(320) })).max(200),
  cc: z.array(z.object({ name: nstr(500), address: str(320) })).max(200),
  attachments: z.array(z.object({ filename: str(500), mime_type: str(200), size: z.number().int() })).max(100),
  body_text: str(25_000),
  body_truncated: z.boolean(),
  label_scores: z.record(z.string().max(40), z.number()),
  priority_reasons: z.array(z.object({ factor: str(100), points: z.number() })).max(30),
  labels_corrected: z.boolean(),
  insight: z
    .object({
      summary: str(2000),
      purpose: nstr(500),
      action_required: z.boolean(),
      facts: z.array(fact).max(30),
      next_steps: z.array(str(500)).max(20),
      people: z.array(z.record(z.string().max(40), z.unknown())).max(30),
      model: str(100),
      created_at: iso,
    })
    .nullable(),
  tasks: z.array(task).max(50),
});

export const dashboard = z.object({
  important: z.array(emailSummary).max(50),
  overdue: z.array(task).max(50),
  due_today: z.array(task).max(50),
  due_soon: z.array(task).max(50),
  suggested_tasks: z.number().int(),
  open_tasks: z.number().int(),
  active_applications: z.number().int(),
  upcoming_interviews: z.array(job).max(50),
  pending_approvals: z.number().int(),
  unread_count: z.number().int(),
  ai_enabled: z.boolean(),
  needs_attention: z.array(emailSummary).max(50).default([]),
  upcoming_events: z.array(calendarEntry).max(50).default([]),
  unread_notifications: z.number().int().default(0),
});

export const THEMES = ["system", "light", "dark"] as const;
export const preferences = z.object({
  ai_enabled: z.boolean(),
  notifications_enabled: z.boolean(),
  reply_tone: str(32),
  theme: z.enum(THEMES).default("system"),
  assistant_detail: z.enum(["concise", "detailed"]).default("concise"),
  auto_extract_tasks: z.boolean().default(true),
  auto_extract_events: z.boolean().default(true),
  auto_confirm_confidence: z.number().min(0).max(1).default(0.85),
  important_min_priority: z.enum(["critical", "high", "medium"]).default("high"),
  low_priority_suggestions: z.boolean().default(true),
  notify_important_email: z.boolean().default(true),
  notify_new_tasks: z.boolean().default(true),
  notify_new_events: z.boolean().default(true),
  notify_suggestions: z.boolean().default(true),
  desktop_notifications: z.boolean().default(true),
  calendar_default_view: z.enum(["month", "week"]).default("month"),
  calendar_auto_add: z.boolean().default(true),
  cleanup_enabled: z.boolean().default(false),
  cleanup_categories: z.array(z.enum(["promotions", "social", "updates", "forums"])).max(4).default(["promotions", "social", "updates"]),
  cleanup_older_than_days: z.number().int().default(30),
  cleanup_interval_days: z.number().int().default(7),
  cleanup_last_run_at: iso.nullable().default(null),
});
export const senderRule = z.object({ id: uuid, pattern: str(320), effect: z.enum(["important", "muted"]) });
export const capabilities = z.object({
  google: z.boolean(),
  ai: z.boolean(),
  ai_model: nstr(100),
  can_create_drafts: z.boolean(),
  can_create_events: z.boolean(),
  can_manage_inbox: z.boolean().default(false),
});

export const proposal = z.object({
  id: uuid,
  action_type: z.enum(["create_draft", "create_calendar_event", "trash_emails", "archive_emails"]),
  summary: str(1000),
  consequences: z.array(str(500)).max(10),
  warnings: z.array(str(1000)).max(10),
  preview: z.record(z.string().max(40), z.unknown()),
  args_hash: z.string().regex(/^[0-9a-f]{64}$/),
  status: z.enum(["pending", "rejected", "expired", "executed", "failed"]),
  expires_at: iso,
  result: z.record(z.string().max(40), z.unknown()).nullable().optional(),
  error: nstr(200).optional(),
});
export const chatMessage = z.object({
  id: uuid,
  role: z.enum(["user", "assistant"]),
  content: str(20_000),
  created_at: iso,
  email_ids: z.array(uuid).max(20),
  proposals: z.array(proposal).max(10),
});

const empty = z.object({}).strict();
const nothing = z.null().or(z.object({}).passthrough()).transform(() => null);

// --- operation table ----------------------------------------------------------------------

interface OpSpec<I extends z.ZodType, O extends z.ZodType> {
  route: string; // a RouteName in background/backend.ts
  input: I;
  output: O;
  timeoutMs?: number;
}
const op = <I extends z.ZodType, O extends z.ZodType>(spec: OpSpec<I, O>) => spec;

export const OPS = {
  dashboard: op({ route: "dashboard", input: empty, output: dashboard }),
  capabilities: op({ route: "capabilities", input: empty, output: capabilities }),
  emails: op({
    route: "emails",
    input: z
      .object({
        query: z
          .object({
            cursor: str(200).optional(),
            limit: z.number().int().min(1).max(100).optional(),
            category: labelSchema.optional(),
            priority: z.array(priority).max(4).optional(),
            action_required: z.boolean().optional(),
            unread: z.boolean().optional(),
            urgent: z.boolean().optional(),
            important: z.boolean().optional(),
            gmail_category: gmailCategory.optional(),
          })
          .strict(),
      })
      .strict(),
    output: z.object({ items: z.array(emailSummary).max(100), next_cursor: nstr(200) }),
  }),
  bulkEmails: op({
    route: "emailsBulk",
    input: z
      .object({
        body: z
          .object({
            action: z.enum(BULK_ACTIONS),
            email_ids: z.array(uuid).max(1000).optional(),
            filter: z
              .object({
                unread: z.boolean().optional(),
                category: labelSchema.optional(),
                priority: z.array(priority).max(4).optional(),
                action_required: z.boolean().optional(),
                urgent: z.boolean().optional(),
                important: z.boolean().optional(),
                gmail_category: gmailCategory.optional(),
              })
              .strict()
              .optional(),
            label: z.string().min(1).max(100).optional(),
          })
          .strict(),
      })
      .strict(),
    output: z.object({
      requested: z.number().int(),
      applied: z.number().int(),
      failed: z.number().int(),
      skipped: z.number().int(),
    }),
    timeoutMs: 60_000,
  }),
  emailDetail: op({ route: "emailDetail", input: z.object({ id: uuid }).strict(), output: emailDetail }),
  correctLabels: op({
    route: "emailLabels",
    input: z.object({ id: uuid, body: z.object({ labels: z.array(labelSchema).max(11) }).strict() }).strict(),
    output: nothing,
  }),
  analyzeEmail: op({
    route: "emailAnalyze",
    input: z.object({ id: uuid }).strict(),
    output: z.object({ queued: z.boolean(), reason: nstr(200) }),
  }),
  tasks: op({
    route: "tasks",
    input: z.object({ query: z.object({ include_closed: z.boolean().optional() }).strict() }).strict(),
    output: z.object({ items: z.array(task).max(500) }),
  }),
  createTask: op({
    route: "taskCreate",
    input: z
      .object({
        body: z
          .object({
            title: z.string().min(1).max(200),
            due_at: iso.nullable().optional(),
            priority: priority.optional(),
            category: taskCategory.optional(),
            description: z.string().max(1000).nullable().optional(),
          })
          .strict(),
      })
      .strict(),
    output: task,
  }),
  updateTask: op({
    route: "taskUpdate",
    input: z
      .object({
        id: uuid,
        body: z
          .object({
            title: z.string().min(1).max(200).optional(),
            description: z.string().max(1000).nullable().optional(),
            status: z.enum(["suggested", "confirmed", "done", "dismissed"]).optional(),
            priority: priority.optional(),
            category: taskCategory.optional(),
            due_at: iso.nullable().optional(),
            remind_at: iso.nullable().optional(),
          })
          .strict(),
      })
      .strict(),
    output: task,
  }),
  deleteTask: op({ route: "taskDelete", input: z.object({ id: uuid }).strict(), output: nothing }),
  calendar: op({
    route: "calendar",
    input: z
      .object({
        query: z.object({ start: iso, end: iso, include_dismissed: z.boolean().optional() }).strict(),
      })
      .strict(),
    output: z.object({ entries: z.array(calendarEntry).max(500), deadlines: z.array(task).max(500) }),
  }),
  createCalendarEntry: op({
    route: "calendarCreate",
    input: z
      .object({
        body: z
          .object({
            title: z.string().min(1).max(200),
            starts_at: iso,
            ends_at: iso.nullable().optional(),
            all_day: z.boolean().optional(),
            location: z.string().max(200).nullable().optional(),
            description: z.string().max(1000).nullable().optional(),
            kind: z.enum(["event", "meeting", "appointment", "interview"]).optional(),
          })
          .strict(),
      })
      .strict(),
    output: calendarEntry,
  }),
  updateCalendarEntry: op({
    route: "calendarUpdate",
    input: z
      .object({
        id: uuid,
        body: z
          .object({
            title: z.string().min(1).max(200).optional(),
            starts_at: iso.optional(),
            ends_at: iso.nullable().optional(),
            all_day: z.boolean().optional(),
            location: z.string().max(200).nullable().optional(),
            description: z.string().max(1000).nullable().optional(),
            kind: z.enum(["event", "meeting", "appointment", "interview"]).optional(),
            status: z.enum(["suggested", "confirmed", "dismissed"]).optional(),
          })
          .strict(),
      })
      .strict(),
    output: calendarEntry,
  }),
  deleteCalendarEntry: op({ route: "calendarDelete", input: z.object({ id: uuid }).strict(), output: nothing }),
  calendarToGoogle: op({ route: "calendarToGoogle", input: z.object({ id: uuid }).strict(), output: proposal }),
  notificationCenter: op({
    route: "notificationCenter",
    input: z.object({ query: z.object({ unread_only: z.boolean().optional() }).strict().optional() }).strict(),
    output: z.object({ items: z.array(notificationItem).max(200), unread: z.number().int() }),
  }),
  notificationsUnread: op({ route: "notificationsUnread", input: empty, output: z.object({ unread: z.number().int() }) }),
  markNotificationsRead: op({
    route: "notificationsRead",
    input: z
      .object({
        body: z
          .object({ ids: z.array(uuid).max(200).optional(), all: z.boolean().optional(), unread: z.boolean().optional() })
          .strict(),
      })
      .strict(),
    output: z.object({ changed: z.number().int(), unread: z.number().int() }),
  }),
  dismissNotifications: op({
    route: "notificationsDismiss",
    input: z
      .object({ body: z.object({ ids: z.array(uuid).max(200).optional(), all: z.boolean().optional() }).strict() })
      .strict(),
    output: z.object({ changed: z.number().int(), unread: z.number().int() }),
  }),
  cleanupPreview: op({ route: "cleanupPreview", input: empty, output: cleanupPreview }),
  cleanupRun: op({ route: "cleanupRun", input: empty, output: cleanupRun, timeoutMs: 120_000 }),
  cleanupRuns: op({ route: "cleanupRuns", input: empty, output: z.array(cleanupRun).max(50) }),
  cleanupUndo: op({ route: "cleanupUndo", input: z.object({ id: uuid }).strict(), output: cleanupRun, timeoutMs: 120_000 }),
  jobs: op({ route: "jobs", input: empty, output: z.object({ items: z.array(job).max(500) }) }),
  updateJob: op({
    route: "jobUpdate",
    input: z
      .object({ id: uuid, body: z.object({ status: jobStatus.optional(), next_action: nstr(300).optional() }).strict() })
      .strict(),
    output: job,
  }),
  preferences: op({ route: "preferences", input: empty, output: preferences }),
  updatePreferences: op({
    route: "preferencesUpdate",
    input: z
      .object({
        body: z
          .object({
            ai_enabled: z.boolean().optional(),
            notifications_enabled: z.boolean().optional(),
            reply_tone: z.enum(["professional", "friendly", "concise"]).optional(),
            theme: z.enum(THEMES).optional(),
            assistant_detail: z.enum(["concise", "detailed"]).optional(),
            auto_extract_tasks: z.boolean().optional(),
            auto_extract_events: z.boolean().optional(),
            auto_confirm_confidence: z.number().min(0.5).max(1).optional(),
            important_min_priority: z.enum(["critical", "high", "medium"]).optional(),
            low_priority_suggestions: z.boolean().optional(),
            notify_important_email: z.boolean().optional(),
            notify_new_tasks: z.boolean().optional(),
            notify_new_events: z.boolean().optional(),
            notify_suggestions: z.boolean().optional(),
            desktop_notifications: z.boolean().optional(),
            calendar_default_view: z.enum(["month", "week"]).optional(),
            calendar_auto_add: z.boolean().optional(),
            cleanup_enabled: z.boolean().optional(),
            cleanup_categories: z.array(z.enum(["promotions", "social", "updates", "forums"])).min(1).max(4).optional(),
            cleanup_older_than_days: z.number().int().min(7).max(3650).optional(),
            cleanup_interval_days: z.union([z.literal(1), z.literal(7), z.literal(14), z.literal(30)]).optional(),
          })
          .strict(),
      })
      .strict(),
    output: preferences,
  }),
  senderRules: op({ route: "senderRules", input: empty, output: z.array(senderRule).max(500) }),
  addSenderRule: op({
    route: "senderRuleCreate",
    input: z
      .object({
        body: z.object({ pattern: z.string().min(3).max(320), effect: z.enum(["important", "muted"]) }).strict(),
      })
      .strict(),
    output: senderRule,
  }),
  deleteSenderRule: op({ route: "senderRuleDelete", input: z.object({ id: uuid }).strict(), output: nothing }),
  assistantSend: op({
    route: "assistantMessage",
    input: z
      .object({
        body: z
          .object({
            conversation_id: uuid.nullable().optional(),
            text: z.string().min(1).max(4000),
            timezone: z.string().max(64).regex(/^[A-Za-z0-9_+\-/]+$/).optional(),
          })
          .strict(),
      })
      .strict(),
    output: z.object({ conversation_id: uuid, message: chatMessage }),
    timeoutMs: 120_000,
  }),
  conversations: op({
    route: "conversations",
    input: empty,
    output: z.object({ items: z.array(z.object({ id: uuid, title: nstr(200), updated_at: iso })).max(100) }),
  }),
  conversation: op({
    route: "conversation",
    input: z.object({ id: uuid }).strict(),
    output: z.object({ id: uuid, title: nstr(200), messages: z.array(chatMessage).max(500) }),
  }),
  deleteConversation: op({ route: "conversationDelete", input: z.object({ id: uuid }).strict(), output: nothing }),
  pendingActions: op({ route: "actions", input: empty, output: z.object({ items: z.array(proposal).max(100) }) }),
  approveAction: op({
    route: "actionApprove",
    input: z.object({ id: uuid, body: z.object({ args_hash: z.string().regex(/^[0-9a-f]{64}$/) }).strict() }).strict(),
    output: proposal,
    timeoutMs: 30_000,
  }),
  rejectAction: op({ route: "actionReject", input: z.object({ id: uuid }).strict(), output: proposal }),
} as const;

export type OpName = keyof typeof OPS;
export const OP_NAMES = Object.keys(OPS) as [OpName, ...OpName[]];
export type OpInput<K extends OpName> = z.input<(typeof OPS)[K]["input"]>;
export type OpOutput<K extends OpName> = z.output<(typeof OPS)[K]["output"]>;

export type EmailSummaryView = z.infer<typeof emailSummary>;
export type EmailDetailView = z.infer<typeof emailDetail>;
export type TaskView = z.infer<typeof task>;
export type JobView = z.infer<typeof job>;
export type DashboardView = z.infer<typeof dashboard>;
export type PreferencesView = z.infer<typeof preferences>;
export type SenderRuleView = z.infer<typeof senderRule>;
export type CapabilitiesView = z.infer<typeof capabilities>;
export type ProposalView = z.infer<typeof proposal>;
export type CalendarEntryView = z.infer<typeof calendarEntry>;
export type NotificationView = z.infer<typeof notificationItem>;
export type CleanupRunView = z.infer<typeof cleanupRun>;
export type CleanupPreviewView = z.infer<typeof cleanupPreview>;
export type BulkAction = (typeof BULK_ACTIONS)[number];
export type GmailCategory = (typeof GMAIL_CATEGORIES)[number];
export type ChatMessageView = z.infer<typeof chatMessage>;
