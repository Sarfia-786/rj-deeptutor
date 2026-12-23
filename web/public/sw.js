// Keep this pool separate from learning content, authenticated pages and APIs.
const CACHE = "rj-deeptutor-r42-static-v2";
const STATIC = ["/manifest.webmanifest", "/logo.png", "/apple-touch-icon.png"];
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.addAll(STATIC)));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.delete("deeptutor-r42-v1"));
});
self.addEventListener("fetch", event => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin ||
      url.search || !STATIC.includes(url.pathname)) return;
  event.respondWith(caches.open(CACHE).then(async cache =>
    (await cache.match(url.pathname)) || fetch(event.request)));
});
