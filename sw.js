/* Gouldian service worker. Keeps the app and the guide's text on the phone so it opens with no signal,
   and keeps pictures, calls and maps as they are viewed or downloaded as a pack. */
const BUILD = '20261230-011011';
const SHELL = 'gouldian-shell-' + BUILD, MEDIA = 'gouldian-media-v1';
const PRECACHE = ["index.html", "manifest.webmanifest", "au.json", "world.json", "traits.json", "media.json", "wmedia.json", "thumbs.json", "colours.json", "gbif.json", "files.json", "land.json", "countries.json", "vendor/leaflet.js", "vendor/leaflet.css", "icons/icon-180.png", "icons/icon-192.png", "fonts/figtree-latin-ext-wght-normal.woff2", "fonts/figtree-latin-wght-normal.woff2", "fonts/newsreader-latin-ext-wght-italic.woff2", "fonts/newsreader-latin-ext-wght-normal.woff2", "fonts/newsreader-latin-wght-italic.woff2", "fonts/newsreader-latin-wght-normal.woff2"];
self.addEventListener('install', e => { e.waitUntil(caches.open(SHELL).then(c => c.addAll(PRECACHE)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('gouldian-shell-') && k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim())); });
const isMedia = p => /\/(t|ph|pl|cp|wp|wl|c|wc|wx|wm)\/[^/]+$/.test(p);
self.addEventListener('fetch', e => {
  const req = e.request; if (req.method !== 'GET') return;
  const url = new URL(req.url); if (url.origin !== location.origin) return;
  if (isMedia(url.pathname)) {   /* the address carries the set's version, so a kept copy is always the right one */
    e.respondWith(caches.open(MEDIA).then(c => c.match(req).then(hit => hit || fetch(req).then(res => { if (res.ok) c.put(req, res.clone()); return res; }))));
    return;
  }
  /* the app itself: the kept copy first; a newer build replaces it at the next launch */
  e.respondWith(caches.open(SHELL).then(c => c.match(req, { ignoreSearch: true }).then(hit => hit || (req.mode === 'navigate' ? c.match('index.html').then(idx => idx || fetch(req)) : fetch(req)))));
});
