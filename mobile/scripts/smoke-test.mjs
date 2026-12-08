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

async function evaluate(expression) {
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
  ws.send(JSON.stringify({ id: 1, method: "Runtime.evaluate", params: { expression, awaitPromise: true, returnByValue: true } }));
  const msg = await Promise.race([reply, sleep(15_000).then(() => ({ error: { message: "evaluate timed out" } }))]);
  ws.close();
  if (msg.error) throw new Error(msg.error.message);
  if (msg.result.exceptionDetails) throw new Error(msg.result.exceptionDetails.text);
  return msg.result.result.value;
}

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

// 2. Back button goes back in the page history instead of closing the app.
await evaluate(`location.href = ${JSON.stringify(SITE + "/forecast/")}; true`).catch(() => {});
await until("/forecast/", async () => (await pageUrl()).startsWith(SITE + "/forecast"));
await sleep(2000);
adb("shell", "input", "keyevent", "KEYCODE_BACK");
const back = await until("back navigation", async () => {
  const url = await pageUrl();
  return url && !url.includes("/forecast") ? url : null;
}, 30_000).catch((err) => String(err));
check(back === SITE + "/" || back === SITE, `back button returned to ${back}`);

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

// 4. No connection: the bundled offline page, then back to the site by itself when the network returns.
adb("shell", "cmd", "connectivity", "airplane-mode", "enable");
await sleep(5000);
adb("shell", "am", "force-stop", PKG);
start();
await until("the offline page", async () => (await pageUrl()) === OFFLINE_PAGE, 60_000);
await sleep(1500);
const offline = await evaluate(`({ title: document.getElementById("title").textContent, online: navigator.onLine })`);
console.log("offline page:", JSON.stringify(offline));
check(offline.title === "İnternet bağlantısı yoxdur", `offline page says "${offline.title}" (navigator.onLine=${offline.online})`);
shot("3-offline");
adb("shell", "cmd", "connectivity", "airplane-mode", "disable");
const recovered = await until("recovery", async () => (await pageUrl()).startsWith(SITE), 90_000).catch(() => false);
check(Boolean(recovered), "the app returned to the site by itself when the network came back");
await sleep(4000);
shot("4-recovered");

console.log(failures ? `\n${failures} check(s) failed` : "\nall checks passed");
process.exit(failures ? 1 : 0);
