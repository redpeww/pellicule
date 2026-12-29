// Réseau d'abord, pour recevoir les mises à jour. Copie locale si le réseau échoue ou traîne.
const CACHE = 'pellicule-1';
const PATIENCE = 3000;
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
  const { request } = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== location.origin || url.pathname.endsWith('.py')) return;
  const online = fetch(request).then(async (reply) => {
    if (reply.ok) await (await caches.open(CACHE)).put(request, reply.clone());
    return reply;
  });
  event.waitUntil(online.catch(() => {}));
  const saved = () => caches.match(request, { ignoreSearch: true });
  const slow = new Promise((done) => setTimeout(done, PATIENCE)).then(saved);
  event.respondWith(Promise.race([online, slow.then((copy) => copy || online)]).catch(async () => (await saved()) || Response.error()));
});
