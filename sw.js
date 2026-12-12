// 新番季度表 offline cache.
// The page, data/*.json and past/*.json are fetched from the network first (so a data update shows up on the next visit)
// and fall back to the cached copy when offline or when the network has not answered within 4 seconds.
// Cover packs (packs/, past/packs/), icons and fonts are served from the cache at once and refreshed in the background.
// past/ (the 往年番剧 tab) is not precached: it is fetched the first time someone opens that tab or has marked a show from it.
const CACHE = 'anime-season-standalone-v1';
const SCOPE = new URL('./', self.location).href;
const PAGE = SCOPE + 'index.html';
const PRECACHE = ['index.html', 'manifest.webmanifest', 'data/anime.json', 'data/meta.json',
  'icons/apple-touch-icon.png', 'icons/favicon.png', 'icons/icon-192.png',
  'fonts/outfit-latin-600-normal.woff2', 'fonts/outfit-latin-800-normal.woff2'];

self.addEventListener('install', e => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(c => Promise.all(PRECACHE.map(u => c.add(SCOPE + u).catch(() => {})))));
});

self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('anime-season-standalone-') && k !== CACHE) await caches.delete(k);
  await self.clients.claim();
})()));

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || !req.url.startsWith(SCOPE)) return;
  // vocab/ is a separate app (英伦日常词) with its own offline cache: leave its requests alone.
  if (/^vocab(?:[/?#]|$)/.test(req.url.slice(SCOPE.length))) return;
  const path = new URL(req.url).pathname;
  if (req.mode === 'navigate') e.respondWith(networkFirst(e, req, PAGE));
  else if (/\/(data|past)\/[^/]+\.json$/.test(path) || path.endsWith('/index.html')) e.respondWith(networkFirst(e, req, req.url.split('?')[0]));
  else e.respondWith(cacheFirst(e, req));
});

// Fetch req and store a good answer under key. The returned promise is the network answer; e stays alive until it is stored.
function fetchAndStore(e, req, key) {
  let done;
  e.waitUntil(new Promise(f => { done = f; }));
  return fetch(req).then(res => {
    if (res.ok && res.type === 'basic') {
      const copy = res.clone();
      caches.open(CACHE).then(c => c.put(key, copy)).catch(() => {}).finally(done);
    } else done();
    return res;
  }, err => { done(); throw err; });
}

async function networkFirst(e, req, key) {
  const net = fetchAndStore(e, req, key);
  const res = await Promise.race([net.catch(() => null), new Promise(f => setTimeout(f, 4000, null))]);
  if (res && res.ok) return res;
  const hit = await caches.match(key, { cacheName: CACHE });
  return hit || res || net;
}

async function cacheFirst(e, req) {
  const net = fetchAndStore(e, req, req.url);
  const hit = await caches.match(req, { cacheName: CACHE });
  if (hit) { net.catch(() => {}); return hit; }
  return net;
}
