// Captures the RADAR side panel (demo data) as PNGs for marketing material.
//   node demo/capture.mjs <outDir>
// Requires `vite build --config demo/vite.config.ts` first and Playwright's Chromium.
import { createReadStream, existsSync, mkdirSync, statSync } from "node:fs";
import { createServer } from "node:http";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

const dist = fileURLToPath(new URL("./dist", import.meta.url));
const out = process.argv[2] ?? fileURLToPath(new URL("./shots", import.meta.url));
mkdirSync(out, { recursive: true });

const TYPES = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml", ".png": "image/png" };
const server = createServer((req, res) => {
  const path = normalize(decodeURIComponent((req.url ?? "/").split("?")[0])).replace(/^([/\\])+/, "");
  let file = join(dist, path || "index.html");
  if (!file.startsWith(dist) || !existsSync(file) || statSync(file).isDirectory()) file = join(dist, "index.html");
  res.writeHead(200, { "content-type": TYPES[extname(file)] ?? "application/octet-stream" });
  createReadStream(file).pipe(res);
});
await new Promise((r) => server.listen(18799, "127.0.0.1", r));

const browser = await chromium.launch();
const W = 400;
const H = 860;

async function session(theme) {
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 3, colorScheme: theme });
  await page.goto(`http://127.0.0.1:18799/?theme=${theme}`);
  await page.getByRole("tab", { name: "Today" }).waitFor();
  await page.waitForTimeout(400);
  return page;
}
const shot = async (page, name) => {
  await page.waitForTimeout(350);
  await page.screenshot({ path: join(out, `${name}.png`) });
  console.log("captured", name);
};
const tab = async (page, name) => {
  await page.getByRole("tab", { name }).click();
  await page.waitForTimeout(300);
};

for (const theme of ["light", "dark"]) {
  const page = await session(theme);
  await shot(page, `${theme}-today`);

  await tab(page, "Inbox");
  const boxes = page.getByRole("checkbox", { name: /Select email from/ });
  await boxes.nth(6).check();
  await boxes.nth(7).check();
  await boxes.nth(8).check();
  await shot(page, `${theme}-inbox`);

  await page.getByRole("button", { name: /Daniel Okafor: Interview/ }).click();
  await page.getByText("Northwind Labs invites you").first().waitFor();
  await shot(page, `${theme}-email`);
  await page.getByRole("button", { name: "Back" }).first().click().catch(() => undefined);

  await tab(page, "Tasks");
  await shot(page, `${theme}-tasks`);

  await tab(page, "Calendar");
  await shot(page, `${theme}-calendar`);

  await tab(page, "Assistant");
  const input = page.getByRole("textbox").last();
  await input.fill("What needs my attention today?");
  await input.press("Enter");
  await input.blur();
  await page.getByText("Here's what needs your attention").waitFor();
  await page.waitForTimeout(400);
  await page.locator("main").evaluate((m) => m.scrollTo(0, 0));
  await shot(page, `${theme}-assistant`);

  await tab(page, "Today");
  await page.getByRole("button", { name: /Notifications/ }).click();
  await page.getByText("Important email from Daniel Okafor").waitFor();
  await shot(page, `${theme}-notifications`);

  await page.getByRole("button", { name: "Settings", exact: true }).click();
  await page.getByText("Appearance").waitFor();
  await page.locator("main").evaluate((m) => {
    const el = [...m.querySelectorAll("h2")].find((h) => h.textContent?.includes("Appearance"));
    const card = el?.parentElement; // the section card that holds the heading
    if (card) m.scrollTop += card.getBoundingClientRect().top - m.getBoundingClientRect().top - 12;
  });
  await shot(page, `${theme}-settings`);
  await page.close();
}

await browser.close();
server.close();
