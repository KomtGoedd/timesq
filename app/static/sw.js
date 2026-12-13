// Minimal service worker: makes the app installable.
// Static files and manuals you opened (US-08) are fetched from the network first
// and fall back to a cache when offline. Other pages are never cached (cart and
// account must stay live). The manuals cache is cleared when you log out.
const CACHE = "timesquare-static-v1";
const KB_CACHE = "timesquare-kb-v1";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;
  const isManual = url.pathname.startsWith("/hulp/kennisbank/artikel/");
  if (!isManual && !url.pathname.startsWith("/static/")) return;
  const cacheName = isManual ? KB_CACHE : CACHE;
  event.respondWith(
    fetch(request)
      .then((response) => {
        if (response.ok && !response.redirected) {
          const copy = response.clone();
          caches.open(cacheName).then((cache) => cache.put(request, copy));
        }
        return response;
      })
      .catch(() => caches.match(request))
  );
});
