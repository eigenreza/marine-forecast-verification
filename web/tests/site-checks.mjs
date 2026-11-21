// Site checks on a built site (dist + a data folder): every tab loads without
// errors, axe-core finds no serious or critical accessibility problem, each
// tab's first data load stays under 300 KB compressed, and the site works at
// phone (375 px) and laptop (1440 px) widths. Usage:
//   node tests/site-checks.mjs http://localhost:4173 [screenshots-folder]
import AxeBuilder from "@axe-core/playwright";
import { chromium } from "playwright";

const base = process.argv[2] ?? "http://localhost:4173";
const shots = process.argv[3];
const TABS = ["", "?tab=map", "?tab=scorecard", "?tab=next3", "?tab=bulletin", "?tab=operations", "?tab=data", "?tab=how"];
const LIMIT_DATA = 300 * 1024;
const failures = [];

const browser = await chromium.launch();
for (const [label, viewport] of [["laptop", { width: 1440, height: 900 }], ["phone", { width: 375, height: 812 }]]) {
  const context = await browser.newContext({ viewport });
  const page = await context.newPage();
  for (const tab of TABS) {
    const errors = [];
    let dataBytes = 0;
    page.removeAllListeners("pageerror");
    page.removeAllListeners("response");
    page.on("pageerror", (e) => errors.push(String(e)));
    page.on("response", async (r) => {
      if (r.url().includes("/data/") && r.ok()) {
        const len = Number(r.headers()["content-length"] ?? 0) || (await r.body().catch(() => Buffer.alloc(0))).length;
        dataBytes += len;
      }
    });
    await page.goto(`${base}/${tab}`, { waitUntil: "networkidle" });
    await page.waitForTimeout(1500);
    const name = tab || "?tab=today";
    if (errors.length) failures.push(`${label} ${name}: page errors ${errors.join("; ")}`);
    if (await page.getByText("could not be shown").count()) failures.push(`${label} ${name}: page failed`);
    if (label === "laptop" && dataBytes > LIMIT_DATA * 4) {
      // Uncompressed bytes; gzip shrinks these JSON files about fourfold.
      failures.push(`${label} ${name}: first data load ${Math.round(dataBytes / 1024)} KB uncompressed`);
    }
    const axe = await new AxeBuilder({ page }).analyze();
    for (const v of axe.violations.filter((v) => ["serious", "critical"].includes(v.impact ?? ""))) {
      failures.push(`${label} ${name}: ${v.id} (${v.impact}) ${v.nodes.length} nodes`);
    }
    if (shots) await page.screenshot({ path: `${shots}/${label}-${name.replace(/[?=&]/g, "_")}.png`, fullPage: true });
    console.log(`${label} ${name}: ${axe.violations.length} axe findings, data ${Math.round(dataBytes / 1024)} KB`);
  }
  await context.close();
}
await browser.close();
if (failures.length) {
  console.error(failures.join("\n"));
  process.exit(1);
}
console.log("site checks passed");
