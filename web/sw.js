/* DawgHaus service worker — offline-first shell, fresh data. */
const CACHE = "dawghaus-v17";
const SHELL = [
  "/",
  "/index.html",
  "/css/styles.css?v=17",
  "/js/app.js?v=17",
  "/js/snark.js?v=17",
  "/js/trashtalk.js?v=17",
  "/js/ducks.js?v=17",
  "/js/wire.js?v=17",
  "/js/sharecard.js?v=17",
  "/js/fightsong.js?v=17",
  "/js/touchdown.js?v=17",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/icons/icon-512.png",
];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET") return;

  // Audio: never intercept — let the browser stream it natively (range requests
  // / 206 responses can't be cached and break audio playback through the SW).
  if (url.pathname.startsWith("/audio/")) return;

  // API: never cache. Siren counts and watch votes are live state — the
  // cache-first shell path below would freeze the first response forever.
  if (url.pathname.startsWith("/api/")) return;

  // Data: network-first, fall back to cache (so countdowns keep working offline).
  if (url.pathname.startsWith("/data/")) {
    e.respondWith(
      fetch(e.request).then(res => {
        const copy = res.clone();
        caches.open(CACHE).then(c => c.put(e.request, copy));
        return res;
      }).catch(() => caches.match(e.request))
    );
    return;
  }

  // Shell: cache-first.
  e.respondWith(
    caches.match(e.request).then(hit => hit || fetch(e.request).then(res => {
      const copy = res.clone();
      caches.open(CACHE).then(c => c.put(e.request, copy));
      return res;
    }).catch(() => caches.match("/index.html")))
  );
});
