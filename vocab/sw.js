// 英伦日常词 offline cache.
// The page, its scripts and the word lists are fetched from the network first (so an update shows up on the next
// visit) and fall back to the cached copy when offline or when the network has not answered within 4 seconds.
// Fonts and icons are served from the cache at once and refreshed in the background.
// Every file is cached at install, so the app works offline after the first visit.
const CACHE = 'uk-vocab-v1';
const SCOPE = new URL('./', self.location).href;
const PAGE = SCOPE + 'index.html';
const FILES = ['index.html', 'core.js', 'study.js', 'views.js', 'w1.js', 'w2.js', 'w3.js', 'w4.js', 'w5.js', 'w6.js',
  'w7.js', 'w8.js', 'w9.js', 'w10.js', 'manifest.webmanifest', 'icons/favicon.png', 'icons/apple-touch-icon.png', 'icons/icon-192.png',
  'fonts/barlow-latin-400-normal.woff2', 'fonts/barlow-latin-500-normal.woff2', 'fonts/barlow-latin-600-normal.woff2',
  'fonts/barlow-condensed-latin-600-normal.woff2', 'fonts/barlow-condensed-latin-700-normal.woff2'];

self.addEventListener('install', e => {
  self.skipWaiting();
  e.waitUntil(caches.open(CACHE).then(c => Promise.all(FILES.map(u => c.add(SCOPE + u).catch(() => {})))));
});

self.addEventListener('activate', e => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k.startsWith('uk-vocab-') && k !== CACHE) await caches.delete(k);
  await self.clients.claim();
})()));

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET' || !req.url.startsWith(SCOPE)) return;
  const url = new URL(req.url), key = url.origin + url.pathname;
  if (req.mode === 'navigate') e.respondWith(networkFirst(e, req, PAGE));
  else if (/\.(woff2|png)$/.test(url.pathname)) e.respondWith(cacheFirst(e, req, key));
  else e.respondWith(networkFirst(e, req, key));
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

async function cacheFirst(e, req, key) {
  const net = fetchAndStore(e, req, key);
  const hit = await caches.match(key, { cacheName: CACHE });
  if (hit) { net.catch(() => {}); return hit; }
  return net;
}
