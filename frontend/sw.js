/* Service worker: cache-first app shell, network-first /api/* (no API caching). */
"use strict";

const CACHE_VERSION = "pakkabol-shell-v11";
const SHELL = [
  "/",
  "/index.html",
  "/styles.css",
  "/app.js",
  "/speech.js",
  "/card.js",
  "/receipt.js",
  "/manifest.webmanifest",
  "/icons/icon.svg",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE_VERSION)
    .then((cache) => cache.addAll(SHELL.map((u) => new Request(u, { cache: "reload" })))).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_VERSION).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

function offlineApiResponse() {
  const body = {
    error: {
      code: "OFFLINE",
      message_hi: "सर्वर से संपर्क नहीं हो पाया।",
      message_en: "Could not reach the PakkaBol server.",
    },
  };
  return new Response(JSON.stringify(body), { status: 503, headers: { "Content-Type": "application/json" } });
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;           // e.g. wa.me: let the browser handle it
  if (url.pathname.startsWith("/api/")) {
    event.respondWith(fetch(req).catch(offlineApiResponse)); // network-first, never cached
    return;
  }
  if (req.method !== "GET") return;
  event.respondWith(
    caches.match(req, { ignoreSearch: true }).then((hit) => {
      if (hit) return hit;
      return fetch(req).then((res) => {
        if (res.ok && res.type === "basic") {
          const copy = res.clone();
          caches.open(CACHE_VERSION).then((cache) => cache.put(req, copy));
        }
        return res;
      }).catch(() => (req.mode === "navigate" ? caches.match("/index.html") : Response.error()));
    })
  );
});
