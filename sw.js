// Chaque version du site est gardée entière : la page, le script et le style vont toujours ensemble,
// et l'app s'ouvre sans réseau. publier.sh remplace « dev » par le numéro de version, partout.
const CACHE = 'pellicule-e4533b3d63';
const MARKED = ['./', 'index.html', 'app.js', 'style.css']; // contiennent le numéro de version
const FILES = [...MARKED, 'manifest.webmanifest', 'icons/icon-180.png', 'icons/icon-192.png'];

// GitHub garde chaque fichier dix minutes de son côté : si un ancien arrive dans le lot, on refuse tout.
// L'app garde alors sa version actuelle et le navigateur réessaie à la prochaine ouverture.
async function save(cache, file) {
  const reply = await fetch(file, { cache: 'reload' });
  if (!reply.ok) throw new Error(`${file} : ${reply.status}`);
  if (MARKED.includes(file) && !(await reply.clone().text()).includes(CACHE)) throw new Error(`${file} : ancienne version`);
  await cache.put(file, reply);
}

self.addEventListener('install', (event) => {
  event.waitUntil(caches.open(CACHE)
    .then((cache) => Promise.all(FILES.map((file) => save(cache, file))))
    .then(() => self.skipWaiting()));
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
  event.respondWith(caches.open(CACHE)
    .then((cache) => cache.match(request, { ignoreSearch: true }))
    .then((saved) => saved || fetch(request)));
});
