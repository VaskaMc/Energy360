// Emulator smoke test for the Energy360 APK. CI runs it inside reactivecircus/android-emulator-runner
// (.github/workflows/android.yml); locally: start an emulator, then `node scripts/smoke-test.mjs path/to.apk`.
// It drives the real app over adb and reads the WebView through its DevTools socket (debug builds only).
// Screenshots go to smoke/. Needs Node 22+ (global fetch and WebSocket).
import { execFileSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";

const APK = process.argv[2] ?? "Energy360-debug.apk";
const PKG = "az.energy360.app";
const SITE = "https://energy360.artoghrul.com";
const OFFLINE_PAGE = "https://localhost/index.html";
const OUT = "smoke";
mkdirSync(OUT, { recursive: true });

const adb = (...args) => execFileSync("adb", args, { encoding: "utf8" }).trim();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const shot = (name) => writeFileSync(`${OUT}/${name}.png`, execFileSync("adb", ["exec-out", "screencap", "-p"]));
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
  if (result.exceptionDetails) throw new Error(result.exceptionDetails.text);
  return result.result.value;
}

const resumed = () => adb("shell", "dumpsys", "activity", "activities", "|", "grep", "-E", "'topResumedActivity|mResumedActivity'", "||", "true");
const network = (on) => {
  adb("shell", "cmd", "connectivity", "airplane-mode", on ? "disable" : "enable");
  for (const radio of ["wifi", "data"]) adb("shell", "svc", radio, on ? "enable" : "disable");
};
const pageUrl = async () => (await page())?.url ?? "";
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
await sleep(3000);
shot("1-online");

// 2. Back walks the page history; at the first page it leaves the app.
// (Page.navigate is a browser-initiated navigation: a script one without a tap would be skipped by back.)
await cdp("Page.navigate", { url: SITE + "/forecast/" });
await until("/forecast/", async () => (await pageUrl()).startsWith(SITE + "/forecast"));
await sleep(2000);
adb("shell", "input", "keyevent", "KEYCODE_BACK");
const back = await until("back navigation", async () => {
  const url = await pageUrl();
  return url && !url.includes("/forecast") ? url : null;
}, 30_000).catch((err) => String(err));
check(back === SITE + "/" || back === SITE, `back button returned to ${back}`);
await sleep(1500);
adb("shell", "input", "keyevent", "KEYCODE_BACK");
await sleep(2000);
const top = resumed();
check(!top.includes(PKG), `back on the first page left the app (${top.split("\n")[0].trim()})`);
start();
await sleep(2000);

// 3. A blob download, made the way web/lib/api.ts download() makes it, lands in Download/Energy360.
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
shot("2-download");

// 4. No connection. With the site's service worker cache (a visit happened above) the cached site opens;
// on a first launch with nothing cached, the bundled offline page opens, and the app returns to the site
// by itself when the network comes back.
network(false);
await sleep(5000);
adb("shell", "am", "force-stop", PKG);
start();
await sleep(8000);
const cached = await pageUrl().catch(() => "");
const probe = await evaluate(`fetch("${SITE}/sw.js?probe=" + Date.now(), { cache: "no-store" }).then(() => "up", () => "down")`).catch((e) => String(e));
console.log(`offline, warm cache: page ${cached || "(none)"}, network ${probe}`);
shot("3-offline-cached");

adb("shell", "pm", "clear", PKG);
start();
// While the failing load is in flight the page still reports the site's URL, so wait for the page itself.
const offlineUrl = await until("the offline page", async () => ((await pageUrl()) === OFFLINE_PAGE ? OFFLINE_PAGE : null), 60_000)
  .catch(async () => `not shown, page is ${await pageUrl().catch(() => "(none)")}`);
check(offlineUrl === OFFLINE_PAGE, `first launch offline shows the bundled page (${offlineUrl})`);
if (offlineUrl === OFFLINE_PAGE) {
  await sleep(1500);
  const offline = await evaluate(`({ title: document.getElementById("title").textContent, online: navigator.onLine, logo: !!document.querySelector("svg.logo") })`);
  console.log("offline page:", JSON.stringify(offline));
  check(offline.title === "İnternet bağlantısı yoxdur", `offline page says "${offline.title}" (navigator.onLine=${offline.online})`);
  check(offline.logo, "offline page has its logo");
  shot("4-offline-page");
  adb("shell", "input", "keyevent", "KEYCODE_BACK");
  await sleep(2000);
  check(!resumed().includes(PKG), "back on the offline page left the app");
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
shot("5-recovered");

console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
