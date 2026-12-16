/* MarketVedaPro: network first (never the browser's HTTP cache), so a new version always shows; the last copy opens when offline. */
const V = 'marketvedapro-r13';
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll(['./','index.html','manifest.webmanifest','pwa.js','icons/icon-192.png','fonts/Martel-ExtraBold.woff','fonts/Hind-Regular.woff','fonts/Hind-SemiBold.woff'].map(u => new Request(u, {cache:'reload'})))).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== V).map(x => caches.delete(x)))).then(() => self.clients.claim())));
self.addEventListener('message', e => { if (e.data === 'skip') self.skipWaiting(); });
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin) return;
  if (u.pathname.includes('/data/')) {            // live data: always from the network; the last copy only when offline
    e.respondWith(fetch(r, {cache:'no-store'}).then(res => { if (res.ok){ const c = res.clone(); caches.open(V).then(x => x.put(u.origin + u.pathname, c)); } return res; })
      .catch(() => caches.match(u.origin + u.pathname).then(m => m || Response.error())));
    return;
  }
  if (u.searchParams.has('u')) return;         // the app's own update check
  e.respondWith(fetch(r, {cache:'no-store'}).then(res => { if (res.ok && !res.redirected){ const c = res.clone(); caches.open(V).then(x => x.put(r, c)); } return res; })
    .catch(() => caches.match(r, {ignoreSearch: r.mode === 'navigate'}).then(m => m || (r.mode === 'navigate' ? caches.match('./') : Response.error()))));
});

/* phone notifications: market updates, gold & silver, IPO alerts (sent by the data service) */
self.addEventListener('push', e => {
  let m = {}; try { m = e.data ? e.data.json() : {}; } catch (x) { m = { t: 'MarketVedaPro', b: e.data ? e.data.text() : '' }; }
  e.waitUntil(self.registration.showNotification(m.t || 'MarketVedaPro', { body: m.b || '', tag: m.tag || undefined, icon: 'icons/icon-192.png', badge: 'icons/icon-192.png', data: { u: m.u || './' } }));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const u = (e.notification.data && e.notification.data.u) || './';
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(ws => {
    const w = ws.find(c => new URL(c.url).origin === location.origin);
    if (w) { return w.focus().then(c => (c || w).navigate ? (c || w).navigate(u).catch(() => {}) : null); }
    return self.clients.openWindow(u);
  }));
});
