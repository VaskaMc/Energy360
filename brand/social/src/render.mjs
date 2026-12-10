// Renders og.html to brand/social/*.png and copies it to web/app (Next serves it as og:image / twitter:image).
// Needs Playwright: npx playwright install chromium (once). Run from anywhere: node brand/social/src/render.mjs
import { chromium } from "playwright";
import { copyFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../../..");
const og = join(root, "brand/social/energy360-og-1200x630.png");
const b = await chromium.launch();
const p = await b.newPage({ viewport: { width: 1200, height: 630 } });
await p.goto(pathToFileURL(join(here, "og.html")).href);
await p.evaluate(() => document.fonts.ready);
await p.screenshot({ path: og });
await b.close();
copyFileSync(og, join(root, "brand/social/energy360-twitter-1200x630.png"));
copyFileSync(og, join(root, "web/app/opengraph-image.png"));
copyFileSync(og, join(root, "web/app/twitter-image.png"));
console.log("written:", og, "and web/app/{opengraph,twitter}-image.png");
