// Keeps the last copy of the app itself, so that it opens (and shows "My pages") without a connection.
// Always the network first: a new version is never hidden. Photos and answers (/api/) are never kept here.
const CACHE = "paperos";
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  const fresh = event.request.mode === "navigate" ? fetch(event.request) : fetch(event.request, { cache: "no-cache" });
  event.respondWith(fresh.then((answer) => {
    if (answer.ok && answer.type === "basic" && !answer.redirected) {
      const copy = answer.clone();
      event.waitUntil(caches.open(CACHE).then((cache) => cache.put(event.request, copy)));
    }
    return answer;
  }).catch(async () => (await caches.match(event.request, { ignoreSearch: true })) || Response.error()));
});
