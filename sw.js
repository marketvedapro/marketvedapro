/* MarketVedaPro: network first (never the browser's HTTP cache), so a new version always shows; the last copy opens when offline. */
const V = 'marketvedapro-r195';
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll(['./','index.html','manifest.webmanifest','pwa.js','icons/icon-192.png','fonts/Martel-ExtraBold.woff','fonts/Hind-Regular.woff','fonts/Hind-SemiBold.woff'].map(u => new Request(u, {cache:'reload'})))).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => e.waitUntil(caches.keys().then(k => Promise.all(k.filter(x => x !== V && x !== 'mvp-go').map(x => caches.delete(x)))).then(() => self.clients.claim())));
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
  const k = ['up','down','gold','ipo','urgent','allot','greet'].includes(m.k) ? m.k : 'up';
  const acts = (m.a || []).slice(0, 2);
  const opts = { body: m.b || '', tag: m.tag || undefined, renotify: !!m.tag, icon: 'icons/n/' + k + '.png', badge: 'icons/n/badge.png',
    timestamp: Date.now(), vibrate: k === 'urgent' ? [120, 60, 120, 60, 240] : [80, 40, 80], requireInteraction: !!m.sticky,
    actions: acts.map(x => ({ action: x.a, title: x.t })), data: { u: m.u || './', a: Object.fromEntries(acts.map(x => [x.a, x.u])) } };
  e.waitUntil(Promise.all([
    self.registration.showNotification(m.t || 'MarketVedaPro', opts),
    // the app, if it's open on screen, shows its own banner too
    self.clients.matchAll({ type: 'window' }).then(ws => ws.forEach(w => w.postMessage({ mvpPush: { t: m.t, b: m.b, u: m.u, k } })))
  ]));
});
self.addEventListener('notificationclick', e => {
  e.notification.close();
  const d = e.notification.data || {}, u = (e.action && d.a && d.a[e.action]) || d.u || './';
  // also leave the target where the app looks when it opens or comes back to the front:
  // iPhone can drop the address of a closed app, or hold back the message to a sleeping one
  const keep = caches.open('mvp-go').then(c => c.put('/__go', new Response(JSON.stringify({ u, at: Date.now() })))).catch(() => {});
  e.waitUntil(keep.then(() => self.clients.matchAll({ type: 'window', includeUncontrolled: true })).then(ws => {
    const w = ws.find(c => new URL(c.url).origin === location.origin);
    // tell the open app where to go (works on iPhone too, where navigate() is missing), and navigate as a backup
    if (w) { w.postMessage({ mvpGo: u }); return w.focus().then(c => { const x = c || w; return x.navigate && new URL(x.url).hash !== new URL(u, location.href).hash ? x.navigate(u).catch(() => {}) : null; }).catch(() => {}); }
    return self.clients.openWindow(u);
  }));
});
