// Garmin AI Coach service worker: app shell cached, encrypted data network-first.
const VERSION = "dp-30fae9406cf6";
const SHELL = ["/", "/index.html", "/app.js?v=30fae9406cf6", "/manifest.webmanifest", "/static/outfit-variable.woff2", "/static/barlow-condensed-500.woff2", "/static/barlow-condensed-600.woff2", "/static/barlow-condensed-700.woff2", "/static/unlock-bg.webp", "/static/icons/apple-touch-icon.png", "/static/icons/icon-192.png", "/static/icons/icon-512.png"];
const NETWORK_FIRST = ["/data.enc.json", "/photos.enc.json", "/analyses.enc.json", "/body.enc.json", "/api/calendar", "/api/analyses", "/api/body"];
self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key !== VERSION).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== location.origin) return;
  if (NETWORK_FIRST.includes(url.pathname)) {
    event.respondWith(fetch(request).then((response) => {
      if (response.ok) { const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(url.pathname, copy)); }
      return response;
    }).catch(() => caches.match(url.pathname).then((hit) => hit || Response.error())));
    return;
  }
  // App shell (HTML/JS/CSS/manifest): network-first so a new deploy shows at once; cache only offline.
  const isStatic = url.pathname.startsWith("/static/");
  if (request.mode === "navigate" || !isStatic) {
    const key = request.mode === "navigate" ? "/" : request;
    event.respondWith(fetch(request, { cache: "no-store" }).then((response) => {
      if (response.ok) { const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(key, copy)); }
      return response;
    }).catch(() => caches.match(key, { ignoreSearch: request.mode === "navigate" }).then((hit) => hit || caches.match("/index.html") || Response.error())));
    return;
  }
  // Fonts, icons, images: versioned by deploy (cache name), cache-first.
  event.respondWith(caches.match(request).then((hit) => hit || fetch(request).then((response) => {
    if (response.ok) { const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(request, copy)); }
    return response;
  })));
});
