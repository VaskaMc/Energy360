/* Energy360 service worker: makes the installed app open fast and open offline, and never keeps an old build.
 *
 *  /_next/static/*, icons      cache first (file names carry a content hash, so a cached file is never stale)
 *  pages and their RSC data    network first, revalidated with the server every time; the cache answers offline
 *                              and while the app restarts (502-504 from nginx)
 *  /api/*, /_deploy, /classic   never touched: live data and the deploy hook always go straight to the server
 *  /downloads/*                never touched: the app installers (100 MB) must not fill the cache
 *
 * Registered as /sw.js?v=<build id> (components/ServiceWorker.tsx). A deploy changes the id, so the browser installs
 * this file again as a new worker: it takes over at once (skipWaiting + clients.claim) and deletes every older cache. */

const VERSION = new URL(self.location.href).searchParams.get("v") || "dev";
const CACHE = "e360-" + VERSION;
const PAGES = ["/", "/panel/", "/review/", "/live/", "/portfolio/", "/forecast/", "/savings/", "/models/", "/assistant/", "/download/"];
const ASSETS = ["/manifest.webmanifest", "/icon.svg", "/icons/icon-192.png", "/icons/icon-512.png", "/icons/maskable-512.png"];
const BYPASS = /^\/(api|_deploy|classic|docs|redoc|openapi\.json|downloads)(\/|$)/;
const IMMUTABLE = /^\/(_next\/static\/|icons\/|icon\.svg|apple-icon\.png|favicon\.ico)/;

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(CACHE);
      // The pages, plus the hashed scripts, styles and fonts they name, so every page opens offline from the first visit.
      const statics = new Set();
      await Promise.all(
        [...PAGES, ...ASSETS].map(async (url) => {
          try {
            const res = await fetch(url, { cache: "no-cache" });
            if (!res.ok || res.redirected) return;
            if (PAGES.includes(url)) {
              const html = await res.clone().text();
              for (const m of html.matchAll(/\/_next\/static\/[^"'\s)\\]+/g)) statics.add(m[0]);
            }
            await cache.put(url, res);
          } catch {
            /* offline during install: cached later, on use */
          }
        }),
      );
      await Promise.all(
        [...statics].map((url) =>
          cache.add(url).catch(() => {
            /* one missing file must not block the install */
          }),
        ),
      );
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => k.startsWith("e360-") && k !== CACHE).map((k) => caches.delete(k)));
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (BYPASS.test(url.pathname) || url.pathname === "/sw.js") return;
  if (req.headers.has("range")) return;
  event.respondWith(IMMUTABLE.test(url.pathname) ? cacheFirst(req) : networkFirst(req));
});

async function cacheFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok && res.type === "basic") cache.put(req, res.clone());
  return res;
}

async function networkFirst(req) {
  const cache = await caches.open(CACHE);
  try {
    // no-cache: always ask the server (a cheap 304 when nothing changed), never the browser's heuristic HTTP cache.
    // A navigation is fetched by URL with redirect "manual", so a /page -> /page/ redirect goes back to the browser as is.
    const res =
      req.mode === "navigate"
        ? await fetch(req.url, { cache: "no-cache", credentials: "same-origin", redirect: "manual" })
        : await fetch(req, { cache: "no-cache" });
    if (res.ok && res.type === "basic") cache.put(req, res.clone());
    // 502-504: the proxy is up but the app is restarting (a deploy, an OS update; a few seconds). The cached page
    // opens instead of nginx's error page, and its API reads retry until the app answers (lib/api.ts).
    if (res.status >= 502 && res.status <= 504) {
      const hit = (await cache.match(req)) || (await cache.match(req, { ignoreSearch: true }));
      if (hit) return hit;
    }
    return res;
  } catch (err) {
    const hit = (await cache.match(req)) || (await cache.match(req, { ignoreSearch: true }));
    if (hit) return hit;
    if (req.mode === "navigate") return offlinePage();
    throw err;
  }
}

function offlinePage() {
  const html = `<!doctype html><html lang="az"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name="theme-color" content="#08141a"><title>Energy360 · bağlantı yoxdur</title>
<style>html,body{margin:0;background:#08141a;color:#e6f0f2;font:16px/1.5 ui-sans-serif,system-ui,sans-serif}main{min-height:100vh;display:flex;flex-direction:column;justify-content:center;padding:max(24px,env(safe-area-inset-top)) 24px max(24px,env(safe-area-inset-bottom));max-width:560px;margin:0 auto;box-sizing:border-box}h1{font-weight:300;font-size:40px;line-height:1.05;letter-spacing:-.02em;margin:0 0 16px}p{color:rgba(230,240,242,.82);font-weight:300;font-size:18px;margin:0 0 32px}button{font:inherit;font-size:11px;letter-spacing:.22em;text-transform:uppercase;color:#e6f0f2;background:none;border:1px solid rgba(214,243,240,.27);height:44px;padding:0 24px;cursor:pointer;align-self:flex-start}</style></head>
<body><main><h1>Bağlantı yoxdur.</h1><p>Energy360 serverə qoşula bilmir. İnternet bərpa olunanda səhifəni yeniləyin.</p><button onclick="location.reload()">Yenidən yoxla</button></main></body></html>`;
  return new Response(html, { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
}
