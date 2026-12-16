"use strict";

const CACHE_NAME = "memory-library-static-20261217a";
const STATIC_PREFIXES = ["/proto/css/", "/proto/assets/", "/proto/js/"];
const DYNAMIC_PATHS = new Set([
  "/proto/js/memory-library-data.js",
  "/proto/js/shelf-books.js"
]);
const SKIP_EXTENSIONS = [".mp4", ".webm"];

function isStaticAsset(pathname) {
  if (DYNAMIC_PATHS.has(pathname)) return false;
  if (SKIP_EXTENSIONS.some((extension) => pathname.endsWith(extension))) return false;
  return STATIC_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

self.addEventListener("install", function () {
  self.skipWaiting();
});

self.addEventListener("activate", function (event) {
  event.waitUntil(
    caches.keys().then(function (keys) {
      return Promise.all(
        keys
          .filter(function (key) {
            return key.startsWith("memory-library-static-") && key !== CACHE_NAME;
          })
          .map(function (key) { return caches.delete(key); })
      );
    }).then(function () {
      return self.clients.claim();
    })
  );
});

self.addEventListener("fetch", function (event) {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  if (url.origin !== self.location.origin) return;
  if (!isStaticAsset(url.pathname)) return;
  event.respondWith(
    caches.open(CACHE_NAME).then(function (cache) {
      return cache.match(event.request).then(function (cached) {
        if (cached) return cached;
        return fetch(event.request).then(function (response) {
          if (response && response.ok && response.type === "basic") {
            cache.put(event.request, response.clone()).catch(function () {});
          }
          return response;
        });
      });
    })
  );
});
