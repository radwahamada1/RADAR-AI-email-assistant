// Composes LinkedIn-ready slides (1080x1350, 4:5) from the raw captures.
//   node demo/compose.mjs <rawDir> <outDir>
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
.eyebrow { margin-top: 56px; font-size: 22px; font-weight: 600; letter-spacing: 0.14em; text-transform: uppercase; color: #0b57d0; }
.dark .eyebrow { color: #8ab4f8; }
h1 { margin-top: 14px; font-size: 64px; line-height: 1.06; font-weight: 700; letter-spacing: -0.02em; }
.sub { margin-top: 20px; font-size: 27px; line-height: 1.4; color: #44516a; max-width: 900px; }
.dark .sub { color: #a9b6cf; }
.row { display: flex; gap: 48px; margin-top: 40px; align-items: center; }
.points { flex: 1; display: flex; flex-direction: column; gap: 22px; padding-top: 10px; }
.point { display: flex; gap: 16px; font-size: 25px; line-height: 1.35; color: #1f2b40; }
.dark .point { color: #d6deee; }
.dot { flex: none; width: 34px; height: 34px; border-radius: 10px; background: #d3e3fd; color: #0b57d0; display: grid; place-items: center; font-size: 19px; font-weight: 700; margin-top: 1px; }
.dark .dot { background: #1f3a6d; color: #a8c7fa; }
.phone { flex: none; width: 420px; height: 903px; border-radius: 40px; padding: 10px; background: #0b1220;
  box-shadow: 0 40px 80px rgba(11, 27, 51, 0.28), 0 8px 20px rgba(11, 27, 51, 0.18); }
.dark .phone { background: #2a3140; box-shadow: 0 40px 90px rgba(0,0,0,0.6); }
.phone img { width: 100%; height: 100%; border-radius: 31px; object-fit: cover; object-position: top; display: block; }
.footer { position: absolute; left: 72px; right: 72px; bottom: 44px; display: flex; justify-content: space-between; font-size: 20px; color: #6b778c; }
.dark .footer { color: #7d89a3; }
.chips { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 30px; }
.chip { padding: 10px 20px; border-radius: 999px; background: rgba(11,87,208,0.09); color: #0b57d0; font-size: 21px; font-weight: 600; }
.trio { position: absolute; left: 0; right: 0; bottom: -120px; height: 900px; }
.trio .phone { position: absolute; width: 380px; height: 818px; }
.trio .p1 { left: 52px; top: 110px; transform: rotate(-7deg); }
.trio .p2 { left: 350px; top: 20px; z-index: 2; }
.trio .p3 { left: 648px; top: 110px; transform: rotate(7deg); }
.badge { display: inline-block; margin-left: 16px; padding: 6px 14px; border-radius: 999px; background: #fef0c7; color: #93370d;
  font-size: 17px; letter-spacing: 0.06em; vertical-align: 3px; }
.dark .badge { background: #4e3a0b; color: #fde68a; }
.note { margin-top: 18px; font-size: 19px; line-height: 1.4; color: #6b778c; font-style: italic; }
.dark .note { color: #8d99b3; }
.phone { position: relative; }
.trio .phone { position: absolute; }
.tag { position: absolute; z-index: 3; top: 22px; right: 22px; padding: 6px 14px; border-radius: 999px; background: #f79009; color: #fff;
  font-size: 17px; font-weight: 700; letter-spacing: 0.06em; text-transform: uppercase; box-shadow: 0 4px 12px rgba(0,0,0,0.25); }
.chip.soon { background: #fef0c7; color: #93370d; }
.pair { display: flex; gap: 40px; justify-content: center; margin-top: 36px; }
.pair .phone { width: 392px; height: 843px; }
`;

const footer = (n, total) => `<div class="footer"><span>RADAR · AI email assistant for Gmail</span><span>${n} / ${total}</span></div>`;
const head = `<div class="brand"><img src="${logo}" alt=""><span>RADAR</span></div>`;

// preview: a prototype of a feature that is built but not yet live — labelled as such on the slide.
const PREVIEW_NOTE = "Prototype preview of an upcoming feature. Screens use fictional demo data.";
const feature = ({ eyebrow, title, sub, points, shot, dark = false, preview = false }) => (n, total) => `
<div class="slide ${dark ? "dark" : ""}">${head}
  <div class="eyebrow">${eyebrow}${preview ? `<span class="badge">Prototype · coming soon</span>` : ""}</div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}
  <div class="row"><div class="points">${points.map((p, i) => `<div class="point"><span class="dot">${i + 1}</span><span>${p}</span></div>`).join("")}
  ${preview ? `<p class="note">${PREVIEW_NOTE}</p>` : ""}</div>
  <div class="phone">${preview ? `<span class="tag">Preview</span>` : ""}<img src="${img(shot)}" alt=""></div></div>${footer(n, total)}</div>`;

const slides = [
  [
    "01-cover",
    () => `<div class="slide">${head}
      <div class="eyebrow">Introducing RADAR</div>
      <h1>Your inbox.<br>Understood. Under control.</h1>
      <p class="sub">An AI assistant inside Chrome that reads your Gmail, finds what matters, and turns emails into tasks, calendar events and clear next steps.</p>
      <div class="chips"><span class="chip">Smart priorities</span><span class="chip">Auto tasks</span><span class="chip">Calendar</span><span class="chip">Human approval</span><span class="chip soon">AI assistant (preview)</span></div>
      <div class="trio"><div class="phone p1"><img src="${img("light-tasks")}"></div><div class="phone p2"><img src="${img("light-today")}"></div><div class="phone p3"><span class="tag">Preview</span><img src="${img("dark-assistant")}"></div></div></div>`,
  ],
  ["02-today", feature({ eyebrow: "Daily briefing", title: "Start with what matters", shot: "light-today",
    points: ["Urgent and actionable email surfaced first", "Deadlines, events and approvals in one view", "Works even without AI, using built-in rules"] })],
  ["03-assistant", feature({ eyebrow: "AI assistant", title: "Ask your inbox anything", shot: "dark-assistant", dark: true, preview: true,
    points: ["Answers grounded in your real emails", "Prepares replies as Gmail drafts", "Nothing is sent or changed without your approval"] })],
  ["04-insight", feature({ eyebrow: "Email insights", title: "Summaries you can trust", shot: "light-email", preview: true,
    points: ["One-paragraph AI summary of important emails", "Every fact backed by a quote from the email", "Transparent priority score: see exactly why"] })],
  ["05-tasks", feature({ eyebrow: "Automatic tasks", title: "Emails become tasks", shot: "light-tasks",
    points: ["Registrations, payments, documents, follow-ups", "Confident tasks added automatically", "Uncertain dates? RADAR asks you to confirm"] })],
  ["06-calendar", feature({ eyebrow: "Calendar", title: "Events found for you", shot: "light-calendar",
    points: ["Meetings, interviews and appointments detected", "Deadlines and events shown side by side", "Linked back to the original email"] })],
  ["07-notifications", feature({ eyebrow: "Notifications", title: "Stay informed, not interrupted", shot: "light-notifications",
    points: ["Notification Center with unread badge in Chrome", "Only important mail and real deadlines notify you", "Low-priority clean-up waits for your approval"] })],
  ["08-inbox", feature({ eyebrow: "Inbox control", title: "Act on many emails at once", shot: "light-inbox",
    points: ["Select by category, priority or filter", "Archive, label, mark read — synced with Gmail", "Moves to Trash only, never permanent deletion"] })],
  [
    "09-themes",
    (n, total) => `<div class="slide">${head}
      <div class="eyebrow">Gmail-inspired design</div><h1>Light or dark — your call</h1>
      <p class="sub">A clean interface that feels at home next to Gmail, with every automation under your control in Settings.</p>
      <div class="pair"><div class="phone"><img src="${img("light-settings")}"></div><div class="phone"><img src="${img("dark-settings")}"></div></div>${footer(n, total)}</div>`,
  ],
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1080, height: 1350 }, deviceScaleFactor: 2 });
for (const [i, [name, render]] of slides.entries()) {
  await page.setContent(`<!doctype html><html><head><meta charset="utf-8"><style>${CSS}</style></head><body>${render(i + 1, slides.length)}</body></html>`);
  await page.waitForLoadState("load");
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log("composed", name);
}

// LinkedIn "document" post: the same slides as one PDF (one 1080x1350 page per slide).
const pages = slides
  .map(([name]) => `<div class="pg"><img src="data:image/png;base64,${readFileSync(join(out, `${name}.png`)).toString("base64")}"></div>`)
  .join("");
await page.setContent(
  `<!doctype html><html><head><meta charset="utf-8"><style>
    @page { size: 1080px 1350px; margin: 0; } * { margin: 0; } body { width: 1080px; }
    .pg { width: 1080px; height: 1350px; page-break-after: always; } .pg img { width: 1080px; height: 1350px; display: block; }
  </style></head><body>${pages}</body></html>`,
);
await page.pdf({ path: join(out, "RADAR-linkedin-carousel-v2.pdf"), width: "1080px", height: "1350px", printBackground: true });
console.log("composed RADAR-linkedin-carousel-v2.pdf");
await browser.close();
