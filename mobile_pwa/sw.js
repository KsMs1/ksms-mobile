"use strict";

const CACHE_NAME = "ksms-mobile-shell-v7";
const functionRoutedPage = new URL(self.location.href).searchParams.has("route");
const functionUrl = `${self.location.origin}${self.location.pathname}`;
const routeUrl = (route) => functionRoutedPage
  ? `${functionUrl}?route=${encodeURIComponent(route)}`
  : route;
const SHELL_FILES = [
  routeUrl("/"),
  `${routeUrl("/app.js")}${functionRoutedPage ? "&" : "?"}v=5`,
  routeUrl("/styles.css"),
  routeUrl("/manifest.json"),
  `${routeUrl("/icons/icon-192.png")}${functionRoutedPage ? "&" : "?"}v=2`,
  `${routeUrl("/icons/icon-512.png")}${functionRoutedPage ? "&" : "?"}v=2`,
  `${routeUrl("/icons/apple-touch-icon.png")}${functionRoutedPage ? "&" : "?"}v=2`,
  `${routeUrl("/icons/favicon.png")}${functionRoutedPage ? "&" : "?"}v=2`,
  `${routeUrl("/icons/logo.png")}${functionRoutedPage ? "&" : "?"}v=2`,
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => cache.addAll(SHELL_FILES))
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key)),
      ))
      .then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  const requestUrl = new URL(event.request.url);
  if (requestUrl.origin !== self.location.origin || event.request.method !== "GET") {
    return;
  }
  if (
    requestUrl.pathname.startsWith("/api/")
    || (requestUrl.searchParams.get("route") || "").startsWith("/api/")
  ) {
    event.respondWith(fetch(event.request, { cache: "no-store" }));
    return;
  }
  event.respondWith(
    caches.match(event.request).then((cached) => cached || fetch(event.request)),
  );
});
