// Emulator smoke test for the Energy360 APK. CI runs it inside reactivecircus/android-emulator-runner
// (.github/workflows/android.yml); locally: start an emulator, then `node scripts/smoke-test.mjs path/to.apk`.
// It drives the real app over adb and reads the WebView through its DevTools socket (debug builds only).
// Screenshots go to smoke/. Needs Node 22+ (global fetch and WebSocket).
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import { inflateSync } from "node:zlib";

const APK = process.argv[2] ?? "Energy360-debug.apk";
const PKG = "az.energy360.app";
const SITE = "https://energy360.artoghrul.com";
const OFFLINE_PAGE = "https://localhost/index.html";
const OUT = "smoke";
const NIGHT = [0x08, 0x14, 0x1a];
mkdirSync(OUT, { recursive: true });

const adb = (...args) => execFileSync("adb", args, { encoding: "utf8" }).trim();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const shot = (name) => {
  const png = execFileSync("adb", ["exec-out", "screencap", "-p"], { maxBuffer: 64 << 20 });
  writeFileSync(`${OUT}/${name}.png`, png);
  return png;
};
let failures = 0;
const check = (ok, what) => {
  console.log(`${ok ? "ok  " : "FAIL"} ${what}`);
  if (!ok) failures++;
};

async function until(what, fn, timeoutMs = 90_000) {
  const start = Date.now();
  let last;
  while (Date.now() - start < timeoutMs) {
    try {
      const value = await fn();
      if (value) return value;
    } catch (err) {
      last = err;
    }
    await sleep(2000);
  }
  throw new Error(`timed out waiting for ${what}${last ? ` (${last.message})` : ""}`);
}

// Minimal PNG reader for adb screencap output (8-bit RGB/RGBA, not interlaced).
function readPng(buf) {
  let pos = 8, width = 0, height = 0, channels = 0;
  const idat = [];
  while (pos < buf.length) {
    const len = buf.readUInt32BE(pos);
    const type = buf.toString("ascii", pos + 4, pos + 8);
    const data = buf.subarray(pos + 8, pos + 8 + len);
    if (type === "IHDR") {
      width = data.readUInt32BE(0);
      height = data.readUInt32BE(4);
      channels = { 2: 3, 6: 4 }[data[9]];
      if (data[8] !== 8 || data[12] !== 0 || !channels) throw new Error("unsupported PNG");
    } else if (type === "IDAT") idat.push(data);
    else if (type === "IEND") break;
    pos += 12 + len;
  }
  const raw = inflateSync(Buffer.concat(idat));
  const stride = width * channels;
  const px = Buffer.alloc(height * stride);
  for (let y = 0; y < height; y++) {
    const filter = raw[y * (stride + 1)];
    const line = raw.subarray(y * (stride + 1) + 1, (y + 1) * (stride + 1));
    for (let x = 0; x < stride; x++) {
      const a = x >= channels ? px[y * stride + x - channels] : 0;
      const b = y > 0 ? px[(y - 1) * stride + x] : 0;
      const c = x >= channels && y > 0 ? px[(y - 1) * stride + x - channels] : 0;
      let v = line[x];
      if (filter === 1) v += a;
      else if (filter === 2) v += b;
      else if (filter === 3) v += (a + b) >> 1;
      else if (filter === 4) {
        const p = a + b - c, pa = Math.abs(p - a), pb = Math.abs(p - b), pc = Math.abs(p - c);
        v += pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
      }
      px[y * stride + x] = v & 255;
    }
  }
  return { width, height, at: (x, y) => [0, 1, 2].map((i) => px[y * stride + x * channels + i]) };
}

const hex = (rgb) => "#" + rgb.map((v) => v.toString(16).padStart(2, "0")).join("");
const luma = (rgb) => 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2];
const isNight = (rgb) => rgb.every((v, i) => Math.abs(v - NIGHT[i]) <= 6);

// Rows y0..y1 of a screenshot: the most common colour (icons and text are a minority) and the brightest pixel.
function band(img, y0, y1) {
  const counts = new Map();
  let max = 0;
  for (let y = Math.max(0, y0); y < Math.min(img.height, y1); y++)
    for (let x = 0; x < img.width; x++) {
      const rgb = img.at(x, y);
      const key = hex(rgb);
      counts.set(key, (counts.get(key) ?? 0) + 1);
      max = Math.max(max, luma(rgb));
    }
  const top = [...counts.entries()].sort((p, q) => q[1] - p[1])[0][0];
  const rgb = [1, 3, 5].map((i) => parseInt(top.slice(i, i + 2), 16));
  return { rgb, colour: top, max: Math.round(max) };
}

// The page must never be under the status or navigation bar: both bars show the night window
// background with light icons, whatever the site's theme.
const density = Number((adb("shell", "wm", "density").match(/(\d+)\s*$/) ?? [0, "160"])[1]) / 160;
function checkSystemBars(name, theme) {
  const img = readPng(shot(name));
  const dp = (v) => Math.max(1, Math.round(v * density));
  const status = band(img, dp(1), dp(20));
  const nav = band(img, img.height - dp(12), img.height - dp(1));
  const page = band(img, Math.round(img.height * 0.35), Math.round(img.height * 0.45));
  console.log(`${theme}: ${img.width}x${img.height} @${density}x, status bar ${status.colour} (brightest ${status.max}), navigation bar ${nav.colour}, page ${page.colour}`);
  check(isNight(status.rgb), `${theme} theme: the status bar shows night, the page is not under it (${status.colour})`);
  check(status.max > 180, `${theme} theme: status bar icons are light (brightest ${status.max})`);
  check(isNight(nav.rgb), `${theme} theme: the navigation bar shows night, the page is not under it (${nav.colour})`);
  return page;
}

// The app's WebView page, through the DevTools socket of the app process.
async function page() {
  const pid = adb("shell", "pidof", PKG);
  if (!pid) return null;
  adb("forward", "tcp:9222", `localabstract:webview_devtools_remote_${pid.split(/\s+/)[0]}`);
  const targets = await (await fetch("http://127.0.0.1:9222/json/list")).json();
  return targets.find((t) => t.type === "page") ?? null;
}

// One DevTools Protocol command to the app's page.
async function cdp(method, params = {}) {
  const target = await page();
  if (!target) throw new Error("no WebView page");
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    ws.onopen = resolve;
    ws.onerror = () => reject(new Error("DevTools socket failed"));
  });
  const reply = new Promise((resolve) => {
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id === 1) resolve(msg);
    };
  });
  ws.send(JSON.stringify({ id: 1, method, params }));
  const msg = await Promise.race([reply, sleep(15_000).then(() => ({ error: { message: `${method} timed out` } }))]);
  ws.close();
  if (msg.error) throw new Error(msg.error.message);
  return msg.result;
}

async function evaluate(expression) {
  const result = await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description ?? result.exceptionDetails.text);
  return result.result.value;
}

// Which activity is in front (empty output would read as "not ours", so fall back to the window manager).
const resumed = () =>
  adb("shell", "dumpsys", "activity", "activities", "|", "grep", "-E", "'topResumedActivity|mResumedActivity'", "||", "true") ||
  adb("shell", "dumpsys", "window", "|", "grep", "-E", "'mCurrentFocus|mFocusedApp'", "||", "true");
const network = (on) => {
  adb("shell", "cmd", "connectivity", "airplane-mode", on ? "disable" : "enable");
  for (const radio of ["wifi", "data"]) adb("shell", "svc", radio, on ? "enable" : "disable");
};
const pageUrl = async () => (await page())?.url ?? "";
// The DevTools target URL shows a browser-initiated navigation as soon as it starts, so waits that
// matter read location from the committed document instead.
const committed = (test) => evaluate(`document.readyState === "complete" && (${test}) ? location.href : ""`);
// A step that throws is one failed check; the next steps still run (and still take their screenshots).
async function step(name, fn) {
  try {
    await fn();
  } catch (err) {
    check(false, `${name}: ${err.message}`);
  }
}
const start = () => adb("shell", "am", "start", "-W", "-n", `${PKG}/.MainActivity`);

// 1. Install and open: the live site loads inside the app.
console.log(adb("install", "-r", APK));
start();
await until("the live site", async () => (await pageUrl()).startsWith(SITE), 120_000);
await until("the page to render", () => evaluate("document.readyState === 'complete' && document.body.innerText.trim().length > 40"));
const info = await evaluate(`({
  title: document.title,
  bridge: typeof Capacitor === "object" && Capacitor.getPlatform(),
  downloads: typeof window.__energy360Save === "function" && typeof window.energy360Files === "object",
  ua: navigator.userAgent,
  text: document.body.innerText.trim().slice(0, 120).replace(/\\s+/g, " ")
})`);
console.log("page:", JSON.stringify(info));
check(info.title.includes("Energy360"), `title is "${info.title}"`);
check(info.bridge === "android", "Capacitor bridge is in the page");
check(info.downloads, "download hook is in the page");
check(info.ua.includes("Energy360Android"), "user agent carries Energy360Android");
console.log("WebView:", (info.ua.match(/Chrome\/[\d.]+/) ?? ["?"])[0]);
const safeArea = await evaluate(`(() => {
  const d = document.createElement("div");
  d.style.cssText = "position:fixed;padding-top:env(safe-area-inset-top);padding-bottom:env(safe-area-inset-bottom)";
  document.body.appendChild(d);
  const s = getComputedStyle(d), r = s.paddingTop + " " + s.paddingBottom;
  d.remove();
  return r;
})()`);
check(safeArea === "0px 0px", `the page gets zero safe-area insets, so nothing is padded twice (${safeArea})`);

// 1b. System bars in the site's dark theme (default) and light theme (localStorage e360.theme, as the menu toggle sets it).
await step("system bars", async () => {
  await sleep(3000);
  checkSystemBars("1-dark", "dark");
  await evaluate("localStorage.setItem('e360.theme', 'light'); true");
  await cdp("Page.reload");
  await until("the light theme", () => evaluate("document.readyState === 'complete' && document.documentElement.dataset.theme === 'light' && document.body.innerText.trim().length > 40"));
  await sleep(3000);
  const lightPage = checkSystemBars("2-light", "light");
  check(luma(lightPage.rgb) > 150, `the light theme is on screen (page ${lightPage.colour})`);
  await evaluate("localStorage.removeItem('e360.theme'); true");
  await cdp("Page.reload");
  await until("the dark theme again", () => evaluate("document.readyState === 'complete' && document.documentElement.dataset.theme === 'dark' && document.body.innerText.trim().length > 40"));
  await sleep(1500);
});

// 2. Back walks the page history; at the first page it leaves the app.
// (Page.navigate is a browser-initiated navigation: a script one without a tap would be skipped by back.)
await step("back button", async () => {
  await cdp("Page.navigate", { url: SITE + "/forecast/" });
  await until("/forecast/", () => committed(`location.pathname.startsWith("/forecast")`));
  await sleep(2000);
  adb("shell", "input", "keyevent", "KEYCODE_BACK");
  const back = await until("back navigation", () => committed(`location.pathname === "/"`), 45_000).catch((err) => String(err));
  check(back === SITE + "/", `back button returned to ${back}`);
  await sleep(2500);
  adb("shell", "input", "keyevent", "KEYCODE_BACK");
  await sleep(2500);
  const top = resumed();
  check(top !== "" && !top.includes(PKG), `back on the first page left the app (${top.split("\n")[0].trim()})`);
  start();
  await sleep(2000);
});

// 3. A blob download, made the way web/lib/api.ts download() makes it, lands in Download/Energy360.
await step("download", async () => {
  const name = `energy360-smoke-${Date.now()}.csv`;
  await evaluate(`(() => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["bina,itki\\nsmoke,1\\n"], { type: "text/csv" }));
    a.download = ${JSON.stringify(name)};
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    return true;
  })()`);
  const saved = await until("the downloaded file", () => {
    const list = adb("shell", "ls", "/sdcard/Download/Energy360/ 2>/dev/null || true");
    return list.includes(name) ? list : null;
  }, 30_000).catch(() => "");
  check(saved.includes(name), `blob download saved as Download/Energy360/${name}`);
  if (saved) check(adb("shell", "cat", `/sdcard/Download/Energy360/${name}`).includes("smoke,1"), "downloaded file has the right content");
  await sleep(2000);
  shot("3-download");
});

// 4. No connection. With the site's service worker cache (a visit happened above) the cached site opens;
// on a first launch with nothing cached, the bundled offline page opens, and the app returns to the site
// by itself when the network comes back.
await step("offline", async () => {
  network(false);
  await sleep(5000);
  adb("shell", "am", "force-stop", PKG);
  start();
  await sleep(8000);
  const cached = await pageUrl().catch(() => "");
  const probe = await evaluate(`fetch("${SITE}/sw.js?probe=" + Date.now(), { cache: "no-store" }).then(() => "up", () => "down")`).catch((e) => String(e));
  console.log(`offline, warm cache: page ${cached || "(none)"}, network ${probe}`);
  shot("4-offline-cached");

  adb("shell", "pm", "clear", PKG);
  start();
  // While the failing load is in flight the page still reports the site's URL, so wait for the page itself.
  const offlineUrl = await until(
    "the offline page",
    () => committed(`location.href === ${JSON.stringify(OFFLINE_PAGE)} && !!document.getElementById("title")`),
    60_000,
  ).catch(async () => `not shown, page is ${await pageUrl().catch(() => "(none)")}`);
  check(offlineUrl === OFFLINE_PAGE, `first launch offline shows the bundled page (${offlineUrl})`);
  if (offlineUrl === OFFLINE_PAGE) {
    await sleep(1500);
    const offline = await evaluate(`({ title: document.getElementById("title").textContent, online: navigator.onLine, logo: !!document.querySelector("svg.logo") })`);
    console.log("offline page:", JSON.stringify(offline));
    check(offline.title === "İnternet bağlantısı yoxdur", `offline page says "${offline.title}" (navigator.onLine=${offline.online})`);
    check(offline.logo, "offline page has its logo");
    shot("5-offline-page");
    adb("shell", "input", "keyevent", "KEYCODE_BACK");
    await sleep(2000);
    const front = resumed();
    check(front !== "" && !front.includes(PKG), "back on the offline page left the app");
    start();
    await sleep(1500);
  }
  network(true);
  const recovered = await until("the site after the network came back", async () => {
    if (!(await pageUrl()).startsWith(SITE)) return false;
    return evaluate("document.readyState === 'complete' && document.title === 'Energy360' && document.body.innerText.trim().length > 40");
  }, 120_000).catch(() => false);
  check(Boolean(recovered), "the app returned to the site by itself when the network came back");
  await sleep(4000);
  shot("6-recovered");
});

console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
