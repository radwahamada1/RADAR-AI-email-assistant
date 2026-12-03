import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import { fileURLToPath } from "node:url";

import { chromium, type BrowserContext, type Worker } from "@playwright/test";

import { STUB_PORT } from "./global-setup";

export interface LoadedExtension {
  context: BrowserContext;
  serviceWorker: Worker;
  extensionId: string;
}

/** Launch Chromium with the unpacked extension from `distDir` (relative to apps/extension). */
export async function loadExtension(distDir: string): Promise<LoadedExtension> {
  const path = fileURLToPath(new URL(`../../${distDir}`, import.meta.url));
  const context = await chromium.launchPersistentContext("", {
    channel: "chromium", // new headless mode supports extensions
    args: [`--disable-extensions-except=${path}`, `--load-extension=${path}`],
  });
  const serviceWorker = context.serviceWorkers()[0] ?? (await context.waitForEvent("serviceworker"));
  return { context, serviceWorker, extensionId: new URL(serviceWorker.url()).host };
}

export type StubMode = "ready" | "not_ready";

const UUID = "0190f0aa-0000-7000-8000-0000000000a1";

/**
 * Minimal stand-in for the RADAR backend (readiness, sign-in, accounts, emails) plus a fake
 * Google consent page that immediately redirects back with a code, so that
 * chrome.identity.launchWebAuthFlow can complete in CI. Sends no CORS headers on purpose: the
 * service worker's host permission must be what grants access, not CORS.
 */
export class StubBackend {
  mode: StubMode = "ready";
  requests: { method: string; path: string; cookie?: string | undefined; auth?: string | undefined; body?: string }[] = [];
  disconnected = false;
  approved = false;
  private server: Server | undefined;

  async start(): Promise<void> {
    this.server = createServer((req, res) => {
      let body = "";
      req.on("data", (chunk) => (body += chunk));
      req.on("end", () => this.handle(req, res, body));
    });
    await new Promise<void>((resolve) => this.server?.listen(STUB_PORT, "127.0.0.1", resolve));
  }

  private handle(req: IncomingMessage, res: ServerResponse, body: string): void {
    const url = new URL(req.url ?? "/", `http://127.0.0.1:${STUB_PORT}`);
    const auth = req.headers.authorization;
    this.requests.push({ method: req.method ?? "", path: url.pathname, cookie: req.headers.cookie, auth, body });
    const json = (status: number, data: unknown) => {
      res.writeHead(status, { "content-type": "application/json" });
      res.end(JSON.stringify(data));
    };
    const authed = auth === "Bearer rdr_at_e2e_access_token";
    const user = { id: "0190f0aa-0000-7000-8000-000000000001", email: "ada@example.com", display_name: "Ada" };

    switch (`${req.method} ${url.pathname}`) {
      case "GET /api/v1/health/ready": {
        const ready = this.mode === "ready";
        return json(ready ? 200 : 503, { status: ready ? "ready" : "not_ready", checks: { database: true, migrations: ready } });
      }
      case "POST /api/v1/auth/google/start": {
        const { redirect_uri } = JSON.parse(body) as { redirect_uri: string };
        const state = "e2e-state-0123456789-abcdefghij";
        const consent = new URL(`/fake-google/authorize`, `http://127.0.0.1:${STUB_PORT}`);
        consent.searchParams.set("redirect_uri", redirect_uri);
        consent.searchParams.set("state", state);
        return json(200, { authorization_url: consent.toString(), state });
      }
      case "GET /fake-google/authorize": {
        const redirect = new URL(url.searchParams.get("redirect_uri") ?? "");
        redirect.searchParams.set("code", "4/e2e-code");
        redirect.searchParams.set("state", url.searchParams.get("state") ?? "");
        res.writeHead(302, { location: redirect.toString() });
        return void res.end();
      }
      case "POST /api/v1/auth/google/callback":
        return json(200, {
          access_token: "rdr_at_e2e_access_token",
          refresh_token: "rdr_rt_e2e_refresh_token",
          token_type: "bearer",
          expires_in: 900,
          user,
        });
      case "GET /api/v1/accounts":
        if (!authed) return json(401, { code: "unauthenticated" });
        return json(200, {
          accounts: this.disconnected
            ? []
            : [
                {
                  id: UUID,
                  email: "ada@example.com",
                  status: "active",
                  sync_state: "idle",
                  initial_sync_completed_at: "2026-11-26T10:00:00Z",
                  last_synced_at: new Date().toISOString(),
                  last_sync_error: null,
                  email_count: 3,
                  pending_jobs: 0,
                  scopes: ["https://www.googleapis.com/auth/gmail.readonly"],
                },
              ],
        });
      case "GET /api/v1/emails":
        if (!authed) return json(401, { code: "unauthenticated" });
        return json(200, {
          items: [1, 2, 3].map((n) => ({
            id: `0190f0aa-0000-7000-8000-00000000000${n}`,
            thread_id: "0190f0aa-0000-7000-8000-0000000000f1",
            from_name: `Sender ${n}`,
            from_address: `s${n}@example.com`,
            subject: n === 1 ? "Interview invitation" : `Subject ${n}`,
            snippet: `Snippet ${n}`,
            internal_date: "2026-11-26T09:00:00Z",
            is_unread: n === 1,
            labels: ["INBOX"],
            has_attachments: false,
            categories: n === 1 ? ["job_application"] : ["newsletters"],
            uncertain_categories: [],
            priority_level: n === 1 ? "high" : "low",
            priority_score: n === 1 ? 55 : 10,
            summary: n === 1 ? "Northwind invites you to an interview on Tuesday." : null,
            action_required: n === 1,
            insight_state: n === 1 ? "done" : "skipped",
          })),
          next_cursor: null,
        });
      case `DELETE /api/v1/accounts/${UUID}`:
        if (!authed) return json(401, { code: "unauthenticated" });
        this.disconnected = true;
        return json(202, { google_revoked: true, data_purge: "scheduled" });
      case "POST /api/v1/auth/logout":
        res.writeHead(204);
        return void res.end();
      default:
        if (url.pathname.startsWith("/api/v1/") && !authed) return json(401, { code: "unauthenticated" });
        return this.product(`${req.method} ${url.pathname}`, body, json);
    }
  }

  /** Phase 5-7 endpoints: dashboard, detail, tasks, jobs, settings, assistant, approvals. */
  private product(key: string, body: string, json: (status: number, data: unknown) => void): void {
    const email1 = "0190f0aa-0000-7000-8000-000000000001";
    const task = {
      id: "0190f0aa-0000-7000-8000-00000000a001",
      title: "Confirm interview slot",
      description: null,
      status: "confirmed",
      priority: "high",
      origin: "extracted",
      due_at: new Date(Date.now() + 5 * 3_600_000).toISOString(),
      due_precision: "datetime",
      due_text: "by 5pm today",
      confidence: 0.9,
      evidence: "Please confirm by 5pm today",
      source_email_id: email1,
      source_subject: "Interview invitation",
      created_at: "2026-11-26T09:00:00Z",
    };
    const proposal = {
      id: "0190f0aa-0000-7000-8000-00000000c001",
      action_type: "create_draft",
      summary: "Draft reply to priya@northwind.example.com",
      consequences: ["Saves a draft reply in your Gmail Drafts.", "Nothing is sent."],
      warnings: [],
      preview: { to: "priya@northwind.example.com", subject: "Re: Interview invitation", body: "Tuesday works for me." },
      args_hash: "b".repeat(64),
      status: this.approved ? "executed" : "pending",
      expires_at: new Date(Date.now() + 900_000).toISOString(),
      result: this.approved ? { id: "r-1", kind: "draft", link: "https://mail.google.com/mail/u/0/#drafts" } : null,
      error: null,
    };
    switch (key) {
      case "GET /api/v1/dashboard":
        return json(200, {
          important: [],
          overdue: [],
          due_today: [task],
          due_soon: [],
          suggested_tasks: 0,
          open_tasks: 1,
          active_applications: 1,
          upcoming_interviews: [],
          pending_approvals: 0,
          unread_count: 1,
          ai_enabled: true,
        });
      case `GET /api/v1/emails/${email1}`:
        return json(200, {
          id: email1,
          thread_id: "0190f0aa-0000-7000-8000-0000000000f1",
          from_name: "Priya",
          from_address: "priya@northwind.example.com",
          subject: "Interview invitation",
          snippet: "Are you free Tuesday?",
          internal_date: "2026-11-26T09:00:00Z",
          is_unread: true,
          labels: ["INBOX"],
          has_attachments: false,
          categories: ["job_application"],
          uncertain_categories: [],
          priority_level: "high",
          priority_score: 55,
          summary: "Northwind invites you to an interview on Tuesday.",
          action_required: true,
          insight_state: "done",
          to: [{ name: "Ada", address: "ada@example.com" }],
          cc: [],
          attachments: [],
          body_text: "Hi Ada, are you free Tuesday at 14:00? <script>alert(1)</script>",
          body_truncated: false,
          label_scores: { job_application: 0.97 },
          priority_reasons: [{ factor: "action_requested", points: 20 }],
          labels_corrected: false,
          insight: {
            summary: "Northwind invites you to an interview on Tuesday.",
            purpose: "interview scheduling",
            action_required: true,
            facts: [{ statement: "Interview on Tuesday at 14:00", kind: "explicit", evidence: "free Tuesday at 14:00" }],
            next_steps: ["Confirm the slot"],
            people: [],
            model: "e2e",
            created_at: "2026-11-26T09:00:00Z",
          },
          tasks: [task],
        });
      case "GET /api/v1/tasks":
        return json(200, { items: [task] });
      case "GET /api/v1/jobs":
        return json(200, { items: [] });
      case "GET /api/v1/preferences":
        return json(200, { ai_enabled: true, notifications_enabled: true, reply_tone: "professional" });
      case "GET /api/v1/sender-rules":
        return json(200, []);
      case "GET /api/v1/capabilities":
        return json(200, { google: true, ai: true, ai_model: "e2e", can_create_drafts: true, can_create_events: true });
      case "GET /api/v1/actions":
        return json(200, { items: [] });
      case "GET /api/v1/notifications":
        return json(200, { items: [] });
      case "POST /api/v1/assistant/messages":
        return json(200, {
          conversation_id: "0190f0aa-0000-7000-8000-00000000d001",
          message: {
            id: "0190f0aa-0000-7000-8000-00000000d002",
            role: "assistant",
            content: "I prepared a draft reply. Review and approve it to save it in Gmail.",
            created_at: new Date().toISOString(),
            email_ids: [email1],
            proposals: [proposal],
          },
        });
      case `POST /api/v1/actions/${proposal.id}/approve`: {
        const { args_hash } = JSON.parse(body) as { args_hash: string };
        if (args_hash !== proposal.args_hash) return json(409, { code: "proposal_invalid" });
        this.approved = true;
        return json(200, { ...proposal, status: "executed", result: { id: "r-1", kind: "draft", link: "https://mail.google.com/mail/u/0/#drafts" } });
      }
      default:
        return json(404, { code: "not_found" });
    }
  }

  async stop(): Promise<void> {
    await new Promise<void>((resolve) => (this.server ? this.server.close(() => resolve()) : resolve()));
    this.server = undefined;
  }
}
