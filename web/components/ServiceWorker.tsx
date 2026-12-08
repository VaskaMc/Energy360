"use client";

import { useEffect } from "react";

// Every build has its own id (next.config.ts). It goes into the worker's URL, so a deploy registers a new worker,
// which takes over at once and deletes the previous build's cache: an installed app never keeps an old build.
const BUILD = process.env.NEXT_PUBLIC_BUILD_ID ?? "dev";

/** Installs public/sw.js in production builds only; next dev never registers it. */
export function ServiceWorker() {
  useEffect(() => {
    if (process.env.NODE_ENV !== "production" || !("serviceWorker" in navigator)) return;
    const register = () => {
      navigator.serviceWorker.register(`/sw.js?v=${encodeURIComponent(BUILD)}`, { scope: "/" }).catch(() => {
        /* no worker (private mode, http): the app still works online */
      });
    };
    if (document.readyState === "complete") register();
    else {
      window.addEventListener("load", register, { once: true });
      return () => window.removeEventListener("load", register);
    }
  }, []);
  return null;
}
