// Réseau d'abord (pour recevoir les mises à jour), copie locale si hors ligne.
const CACHE = 'pellicule-1';
const FILES = ['./', 'index.html', 'app.js', 'style.css', 'manifest.webmanifest', 'icons/icon-180.png', 'icons/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(FILES)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((n) => n.startsWith('pellicule-') && n !== CACHE).map((n) => caches.delete(n))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== 'GET' || url.origin !== location.origin || url.pathname.endsWith('.py')) return;
  event.respondWith(fetch(event.request).then((reply) => {
    if (reply.ok) { const copy = reply.clone(); event.waitUntil(caches.open(CACHE).then((c) => c.put(event.request, copy))); }
    return reply;
  }).catch(async () => (await caches.match(event.request, { ignoreSearch: true })) || Response.error()));
});
