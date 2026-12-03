// "What is RADAR?" explainer carousel for LinkedIn (1080x1350, 4:5), same look as compose.mjs.
//   node demo/compose-explainer.mjs <rawDir> <outDir>
import { mkdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { chromium } from "@playwright/test";

const raw = process.argv[2];
const out = process.argv[3];
mkdirSync(out, { recursive: true });
const img = (name) => `data:image/png;base64,${readFileSync(join(raw, `${name}.png`)).toString("base64")}`;
const logo = `data:image/svg+xml;base64,${readFileSync(new URL("../public/brand/radar-mark.svg", import.meta.url)).toString("base64")}`;

const CSS = `
* { box-sizing: border-box; margin: 0; }
body { width: 1080px; height: 1350px; overflow: hidden; font-family: "Segoe UI Variable Display", "Segoe UI", Roboto, Arial, sans-serif; -webkit-font-smoothing: antialiased; }
.slide { position: relative; width: 1080px; height: 1350px; padding: 72px 72px 0; overflow: hidden; color: #0b1b33;
  background: radial-gradient(1200px 700px at 110% -10%, #c2d7ff 0%, rgba(194,215,255,0) 60%),
              radial-gradient(900px 600px at -20% 110%, #d3f1e4 0%, rgba(211,241,228,0) 55%), #f6f8fc; }
.slide.dark { color: #e8eefc; background: radial-gradient(1200px 700px at 110% -10%, #1d3a7a 0%, rgba(29,58,122,0) 60%),
              radial-gradient(900px 600px at -20% 110%, #0f3b33 0%, rgba(15,59,51,0) 55%), #0d1117; }
.brand { display: flex; align-items: center; gap: 14px; font-weight: 600; font-size: 26px; letter-spacing: 0.08em; }
.brand img { width: 44px; height: 44px; }
.eyebrow { margin-top: 52px; font-size: 22px; font-weight: 600; letter-spacing: 0.14em; text-transform: uppercase; color: #0b57d0; }
.dark .eyebrow { color: #8ab4f8; }
h1 { margin-top: 14px; font-size: 62px; line-height: 1.06; font-weight: 700; letter-spacing: -0.02em; }
.sub { margin-top: 20px; font-size: 27px; line-height: 1.4; color: #44516a; max-width: 920px; }
.dark .sub { color: #a9b6cf; }
.row { display: flex; gap: 48px; margin-top: 40px; align-items: center; }
.points { flex: 1; display: flex; flex-direction: column; gap: 22px; padding-top: 10px; }
.point { display: flex; gap: 16px; font-size: 25px; line-height: 1.35; color: #1f2b40; }
.dark .point { color: #d6deee; }
.dot { flex: none; width: 34px; height: 34px; border-radius: 10px; background: #d3e3fd; color: #0b57d0; display: grid; place-items: center; font-size: 19px; font-weight: 700; margin-top: 1px; }
.dark .dot { background: #1f3a6d; color: #a8c7fa; }
.phone { position: relative; flex: none; width: 420px; height: 903px; border-radius: 40px; padding: 10px; background: #0b1220;
  box-shadow: 0 40px 80px rgba(11, 27, 51, 0.28), 0 8px 20px rgba(11, 27, 51, 0.18); }
.dark .phone { background: #2a3140; box-shadow: 0 40px 90px rgba(0,0,0,0.6); }
.phone img { width: 100%; height: 100%; border-radius: 31px; object-fit: cover; object-position: top; display: block; }
.footer { position: absolute; left: 72px; right: 72px; bottom: 44px; display: flex; justify-content: space-between; font-size: 20px; color: #6b778c; }
.dark .footer { color: #7d89a3; }
.chips { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 30px; }
.chip { padding: 10px 20px; border-radius: 999px; background: rgba(11,87,208,0.09); color: #0b57d0; font-size: 21px; font-weight: 600; }
.chip.soon { background: #fef0c7; color: #93370d; }
.dark .chip { background: rgba(138,180,248,0.14); color: #a8c7fa; }
.trio { position: absolute; left: 0; right: 0; bottom: -120px; height: 880px; }
.trio .phone { position: absolute; width: 380px; height: 818px; }
.trio .p1 { left: 52px; top: 110px; transform: rotate(-7deg); }
.trio .p2 { left: 350px; top: 20px; z-index: 2; }
.trio .p3 { left: 648px; top: 110px; transform: rotate(7deg); }
.badge { display: inline-block; margin-left: 16px; padding: 6px 14px; border-radius: 999px; background: #fef0c7; color: #93370d;
  font-size: 17px; letter-spacing: 0.06em; vertical-align: 3px; }
.dark .badge { background: #4e3a0b; color: #fde68a; }
.note { margin-top: 18px; font-size: 19px; line-height: 1.4; color: #6b778c; font-style: italic; }
.dark .note { color: #8d99b3; }
.tag { position: absolute; z-index: 3; top: 22px; right: 22px; padding: 6px 14px; border-radius: 999px; background: #f79009; color: #fff;
  font-size: 17px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; box-shadow: 0 4px 12px rgba(0,0,0,0.25); }
.pair { display: flex; gap: 40px; justify-content: center; margin-top: 40px; }
.pair .phone { width: 392px; height: 843px; }

/* explainer-only blocks */
.card { background: rgba(255,255,255,0.78); border: 1px solid #dbe3f0; border-radius: 28px; padding: 34px 36px; box-shadow: 0 10px 30px rgba(11,27,51,0.06); }
.dark .card { background: rgba(22,31,46,0.85); border-color: #26344b; box-shadow: none; }
.vs { display: grid; grid-template-columns: 1fr 1fr; gap: 28px; margin-top: 48px; }
.vs h2 { font-size: 30px; font-weight: 700; margin-bottom: 22px; display: flex; align-items: center; gap: 12px; }
.vs ul { list-style: none; padding: 0; display: flex; flex-direction: column; gap: 20px; }
.vs li { font-size: 24px; line-height: 1.38; color: #34415a; padding-left: 34px; position: relative; }
.vs li::before { position: absolute; left: 0; top: 0; font-weight: 700; }
.vs .bad li::before { content: "✕"; color: #c5221f; }
.vs .good li::before { content: "✓"; color: #137333; }
.vs .good { border-color: #a8c7fa; background: rgba(232,240,254,0.9); }
.quote { margin-top: 30px; font-size: 25px; line-height: 1.45; color: #44516a; text-align: center; }
.quote b { color: #0b57d0; }

.steps { margin-top: 40px; display: flex; flex-direction: column; gap: 0; }
.step { display: grid; grid-template-columns: 64px 1fr; gap: 24px; position: relative; padding-bottom: 26px; }
.step:not(:last-child)::after { content: ""; position: absolute; left: 31px; top: 64px; bottom: 0; width: 2px; background: #c6d4ec; }
.num { width: 64px; height: 64px; border-radius: 50%; background: #0b57d0; color: #fff; display: grid; place-items: center; font-size: 26px; font-weight: 700; z-index: 1; }
.step h3 { font-size: 29px; font-weight: 700; margin-top: 4px; }
.step p { font-size: 22px; line-height: 1.38; color: #44516a; margin-top: 4px; }
.step code { display: inline-block; margin-top: 8px; font: 600 18px/1.3 Consolas, "Cascadia Mono", monospace; color: #0b57d0; background: #e8f0fe; padding: 6px 12px; border-radius: 8px; }
.example { margin-top: 26px; padding: 18px 24px; border-radius: 18px; background: #0b1b33; color: #e8eefc; font-size: 22px; }
.example span { color: #8ab4f8; font-weight: 600; }

.approve { width: 470px; flex: none; }
.approve .t { font-size: 27px; font-weight: 700; }
.approve .why { font-size: 21px; line-height: 1.42; color: #44516a; margin-top: 12px; }
.approve .btns { display: flex; gap: 14px; margin-top: 24px; }
.btn { padding: 14px 26px; border-radius: 999px; font-size: 21px; font-weight: 600; border: 1.5px solid #c6d4ec; color: #0b57d0; background: #fff; }
.btn.primary { background: #0b57d0; color: #fff; border-color: #0b57d0; }
.approve .foot { margin-top: 18px; font-size: 19px; color: #6b778c; }

.arch { display: grid; grid-template-columns: repeat(4, 1fr); gap: 18px; margin-top: 44px; }
.node { padding: 26px 22px; border-radius: 22px; position: relative; }
.node .where { font-size: 15px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; color: #8ab4f8; }
.node h3 { font-size: 25px; font-weight: 700; margin-top: 8px; line-height: 1.15; }
.node ul { list-style: none; padding: 0; margin-top: 14px; display: flex; flex-direction: column; gap: 9px; font-size: 18px; line-height: 1.3; color: #a9b6cf; }
.node:not(:last-child)::after { content: "⇄"; position: absolute; right: -17px; top: 44%; font-size: 24px; color: #8ab4f8; z-index: 2; }
.stack { margin-top: 36px; }
.stack .chips { margin-top: 14px; }
.label { font-size: 18px; font-weight: 700; letter-spacing: 0.12em; text-transform: uppercase; color: #7d89a3; }
.nums { display: grid; grid-template-columns: repeat(3, 1fr); gap: 18px; margin-top: 40px; }
.nums div { padding: 24px 26px; border-radius: 22px; }
.nums b { display: block; font-size: 54px; font-weight: 700; letter-spacing: -0.02em; color: #e8eefc; }
.nums span { font-size: 20px; color: #a9b6cf; }

.road { display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; margin-top: 46px; }
.road .card { padding: 30px 28px; }
.pill { display: inline-block; padding: 7px 16px; border-radius: 999px; font-size: 17px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; }
.pill.done { background: #e6f4ea; color: #137333; }
.pill.next { background: #fef0c7; color: #93370d; }
.pill.later { background: #eceff4; color: #5f6b80; }
.road h3 { font-size: 27px; font-weight: 700; margin-top: 16px; }
.road ul { margin-top: 14px; padding-left: 22px; display: flex; flex-direction: column; gap: 10px; font-size: 20px; line-height: 1.35; color: #44516a; }
.cta { margin-top: 44px; padding: 40px 44px; border-radius: 28px; background: #0b57d0; color: #fff; }
.cta h2 { font-size: 40px; font-weight: 700; line-height: 1.15; }
.cta p { margin-top: 12px; font-size: 24px; color: #d3e3fd; line-height: 1.4; }

.slide.center { display: flex; flex-direction: column; }
.body { flex: 1; display: flex; flex-direction: column; justify-content: center; padding-bottom: 110px; }
.body .eyebrow { margin-top: 0; }
.center .step { padding-bottom: 40px; }
.center .vs li { font-size: 26px; }
.center .vs ul { gap: 26px; }
.center .road ul { font-size: 22px; gap: 14px; }
.center .road .card { min-height: 430px; }
.center .nums { margin-top: 48px; }
`;

const footer = (n, total) => `<div class="footer"><span>RADAR · AI email assistant for Gmail</span><span>${n} / ${total}</span></div>`;
const head = `<div class="brand"><img src="${logo}" alt=""><span>RADAR</span></div>`;
const PREVIEW_NOTE = "Prototype preview of an upcoming feature. Screens use fictional demo data.";

const feature = ({ eyebrow, title, sub, points, shot, dark = false, preview = false }) => (n, total) => `
<div class="slide ${dark ? "dark" : ""}">${head}
  <div class="eyebrow">${eyebrow}${preview ? `<span class="badge">Prototype · coming soon</span>` : ""}</div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}
  <div class="row"><div class="points">${points.map((p, i) => `<div class="point"><span class="dot">${i + 1}</span><span>${p}</span></div>`).join("")}
  ${preview ? `<p class="note">${PREVIEW_NOTE}</p>` : ""}</div>
  <div class="phone">${preview ? `<span class="tag">Preview</span>` : ""}<img src="${img(shot)}" alt=""></div></div>${footer(n, total)}</div>`;

const slides = [
  ["01-what-is-radar", () => `<div class="slide">${head}
    <div class="eyebrow">What is RADAR?</div>
    <h1>An assistant that sits next to Gmail and tells you what matters.</h1>
    <p class="sub">A Chrome side panel that turns your inbox into priorities, tasks and calendar events, and never changes your mail without your OK.</p>
    <div class="trio"><div class="phone p1"><img src="${img("light-tasks")}"></div><div class="phone p2"><img src="${img("light-today")}"></div><div class="phone p3"><img src="${img("light-calendar")}"></div></div></div>`],

  ["02-problem", (n, t) => `<div class="slide center">${head}<div class="body">
    <div class="eyebrow">The problem</div>
    <h1>Important email gets buried. So do the deadlines inside it.</h1>
    <div class="vs">
      <div class="card bad"><h2>Without RADAR</h2><ul>
        <li>An interview invite hides between newsletters</li>
        <li>A deadline is one sentence in paragraph three</li>
        <li>Meetings get copied to a calendar by hand</li>
        <li>Clean-up means hundreds of clicks</li></ul></div>
      <div class="card good"><h2>With RADAR</h2><ul>
        <li>What needs you today, ranked, with the reason</li>
        <li>Deadlines become tasks automatically</li>
        <li>Meetings become calendar events</li>
        <li>Clean-up is suggested, and waits for you</li></ul></div>
    </div>
    <p class="quote">Built for students, job seekers and busy professionals who live in Gmail.</p>
    </div>${footer(n, t)}</div>`],

  ["03-how-it-works", (n, t) => `<div class="slide center">${head}<div class="body">
    <div class="eyebrow">How it works</div>
    <h1>One email, five steps</h1>
    <div class="example">Example email: <span>“Registration closes November 30 — secure your seat”</span></div>
    <div class="steps">
      <div class="step"><div class="num">1</div><div><h3>Sync</h3><p>Connect Gmail once with Google sign-in. RADAR reads your last 30 days and checks for new mail every 5 minutes.</p></div></div>
      <div class="step"><div class="num">2</div><div><h3>Classify</h3><p>A machine-learning model sorts it into a category.</p><code>category: Events</code></div></div>
      <div class="step"><div class="num">3</div><div><h3>Extract</h3><p>Rules find the deadline and turn it into a task linked to the email.</p><code>task: Register · due Nov 30</code></div></div>
      <div class="step"><div class="num">4</div><div><h3>Prioritise, and explain why</h3><p>A transparent score, with the reasons shown next to it.</p><code>CRITICAL · deadline in 2 days · “secure your seat”</code></div></div>
      <div class="step"><div class="num">5</div><div><h3>Notify, then wait for you</h3><p>You get a notification. Anything that would change Gmail waits for your approval.</p></div></div>
    </div></div>${footer(n, t)}</div>`],

  ["04-today", feature({ eyebrow: "Daily briefing", title: "Know what needs you today", shot: "light-today",
    points: ["Unread mail, open tasks and job applications at a glance", "“Needs your attention”, ranked by priority", "Every priority comes with the reason why", "Works without AI, using built-in ML and rules"] })],

  ["05-tasks-calendar", (n, t) => `<div class="slide">${head}
    <div class="eyebrow">Tasks &amp; calendar</div><h1>Your email, organised for you</h1>
    <p class="sub">Deadlines, payments and registrations become tasks. Meetings and interviews become events. Each one links back to its email. Unsure? RADAR asks you first.</p>
    <div class="pair"><div class="phone"><img src="${img("light-tasks")}"></div><div class="phone"><img src="${img("light-calendar")}"></div></div>${footer(n, t)}</div>`],

  ["06-approval", (n, t) => `<div class="slide">${head}
    <div class="eyebrow">You stay in control</div><h1>Nothing changes until you click Approve</h1>
    <div class="row" style="align-items:flex-start">
      <div class="points" style="gap:30px">
        <div class="card approve"><div class="t">Archive 38 low-priority emails</div>
          <div class="why">Why: low priority, no action or deadline, older than 3 days. They stay in All Mail. Starred and important mail is never included.</div>
          <div class="btns"><span class="btn primary">✓ Approve &amp; archive</span><span class="btn">Dismiss</span></div>
          <div class="foot">Ignore it, and nothing happens.</div></div>
        <div class="point"><span class="dot">✓</span><span>Every suggestion says what, why, and how to undo it</span></div>
        <div class="point"><span class="dot">✓</span><span>What you approve is exactly what runs</span></div>
        <div class="point"><span class="dot">✓</span><span>Nothing is ever permanently deleted</span></div>
      </div>
      <div class="phone" style="width:370px;height:796px"><img src="${img("light-notifications")}"></div></div>${footer(n, t)}</div>`],

  ["07-inbox", feature({ eyebrow: "Inbox control", title: "Act on many emails at once", shot: "light-inbox",
    points: ["Filter by category and priority", "Mark read, archive, label or mute in one step", "Every action syncs back to Gmail", "Notifications and a badge for important mail"] })],

  ["08-under-the-hood", (n, t) => `<div class="slide dark center">${head}<div class="body">
    <div class="eyebrow">Under the hood</div><h1>How RADAR is built</h1>
    <p class="sub">The extension talks only to RADAR's backend. Only the backend talks to Google and the AI provider.</p>
    <div class="arch">
      <div class="card node"><div class="where">In Chrome</div><h3>Side-panel extension</h3><ul><li>React + TypeScript</li><li>Manifest V3</li><li>No Google secrets</li></ul></div>
      <div class="card node"><div class="where">Server</div><h3>API</h3><ul><li>FastAPI (Python)</li><li>Google OAuth + PKCE</li><li>Approval engine</li></ul></div>
      <div class="card node"><div class="where">Server</div><h3>Worker + DB</h3><ul><li>PostgreSQL</li><li>Sync, classify, extract</li><li>Encrypted tokens</li></ul></div>
      <div class="card node"><div class="where">External</div><h3>Google &amp; AI</h3><ul><li>Gmail API</li><li>Claude or Groq</li><li>AI is optional</li></ul></div>
    </div>
    <div class="stack"><div class="label">Stack</div><div class="chips">
      <span class="chip">React 19</span><span class="chip">TypeScript</span><span class="chip">Tailwind</span><span class="chip">FastAPI</span><span class="chip">PostgreSQL</span><span class="chip">SQLAlchemy</span><span class="chip">scikit-learn</span><span class="chip">Playwright</span></div></div>
    <div class="nums"><div class="card"><b>331</b><span>automated tests</span></div><div class="card"><b>AES-GCM</b><span>encrypted Google tokens</span></div><div class="card"><b>0</b><span>changes without approval</span></div></div>
    </div>${footer(n, t)}</div>`],

  ["09-assistant", feature({ eyebrow: "AI assistant", title: "Next: ask your inbox anything", shot: "dark-assistant", dark: true, preview: true,
    points: ["“What's due this week?” answered from your real emails", "Every fact quotes the email it came from", "Drafts actions, but you approve them", "Backend built and tested; this screen is a design"] })],

  ["10-roadmap", (n, t) => `<div class="slide center">${head}<div class="body">
    <div class="eyebrow">Where RADAR is going</div><h1>Built, tested, and growing</h1>
    <div class="road">
      <div class="card"><span class="pill done">Done</span><h3>Working today</h3><ul><li>Gmail sync</li><li>Priorities, tasks, calendar</li><li>Notifications, bulk actions</li><li>Approval-based clean-up</li></ul></div>
      <div class="card"><span class="pill next">Next</span><h3>AI layer</h3><ul><li>Assistant chat</li><li>AI email summaries</li><li>AI consent setting</li></ul></div>
      <div class="card"><span class="pill later">Later</span><h3>Public launch</h3><ul><li>Hosted backend</li><li>Google verification</li><li>Chrome Web Store</li></ul></div>
    </div>
    <div class="cta"><h2>What's the one email task you'd hand to an assistant first?</h2><p>Tell me in the comments. Feedback shapes what RADAR does next.</p></div>
    </div>${footer(n, t)}</div>`],
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1080, height: 1350 }, deviceScaleFactor: 2 });
for (const [i, [name, render]] of slides.entries()) {
  await page.setContent(`<!doctype html><html><head><meta charset="utf-8"><style>${CSS}</style></head><body>${render(i + 1, slides.length)}</body></html>`);
  await page.waitForLoadState("load");
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log("composed", name);
}

const pages = slides
  .map(([name]) => `<div class="pg"><img src="data:image/png;base64,${readFileSync(join(out, `${name}.png`)).toString("base64")}"></div>`)
  .join("");
await page.setContent(
  `<!doctype html><html><head><meta charset="utf-8"><style>
    @page { size: 1080px 1350px; margin: 0; } * { margin: 0; } body { width: 1080px; }
    .pg { width: 1080px; height: 1350px; page-break-after: always; } .pg img { width: 1080px; height: 1350px; display: block; }
  </style></head><body>${pages}</body></html>`,
);
await page.pdf({ path: join(out, "RADAR-what-is-radar.pdf"), width: "1080px", height: "1350px", printBackground: true });
console.log("composed RADAR-what-is-radar.pdf");
await browser.close();
