const CACHE_NAME = "aza-terminal-v10";
const CORE_ASSETS = [
  "/",
  "/styles.css",
  "/creative_studio.js",
  "/resonance_studio.js",
  "/flow_studio.js",
  "/selftest.js",
  "/app.js",
  "/manifest.json",
  "/icon.svg",
  "/vendor/xterm.min.js",
  "/vendor/xterm.min.css",
  "/vendor/addon-fit.min.js"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);

  // Skip cross-origin requests (e.g., on-demand WebGPU HuggingFace weights) and live API/WS routes
  if (url.origin !== self.location.origin) {
    return;
  }
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) {
    return;
  }

  event.respondWith(
    caches.open(CACHE_NAME).then((cache) =>
      cache.match(event.request, url.pathname === "/" ? { ignoreSearch: true } : undefined).then((cached) => {
        const networkFetch = fetch(event.request)
          .then((resp) => {
            if (resp && resp.ok) {
              cache.put(event.request, resp.clone()).catch(() => {});
            }
            return resp;
          })
          .catch(() => null);

        if (cached) {
          event.waitUntil(networkFetch);
          return cached;
        }
        return networkFetch.then((resp) => {
          if (resp) return resp;
          if (event.request.mode === "navigate" || url.pathname === "/") {
            return cache.match("/", { ignoreSearch: true });
          }
          return Response.error();
        });
      })
    )
  );
});
