// MarketVedaPro phone notifications (Web Push).
// Stores browser push subscriptions in KV and sends, on market days:
//   - 9:20 AM open, 1:00 PM midday, 3:45 PM close: one Nifty/Sensex/stocks update and one gold/silver update
//   - IPO alerts: opens today, last day to apply, allotment out, lists today
// VAPID (RFC 8292) and aes128gcm payload encryption (RFC 8291) with WebCrypto only.
// A subscription holds no personal data: just the browser's push address and which alert types are on.

import { liveSnapshot } from "./live.js";
import { HOLIDAYS } from "./holidays.js";
import { onRegistrar } from "./allot.js";

const LIVE = "https://marketvedapro.com/data/live.json";
const SITE = "https://marketvedapro.com/";
const PER_RUN = 40; // stays under the free plan's subrequest limit; the rest go out on the next run
const TYPES = ["mkt", "metal", "ipo"];

const te = new TextEncoder();
const b64u = buf => { let s = ""; new Uint8Array(buf).forEach(b => s += String.fromCharCode(b)); return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); };
const unb64u = s => { s = s.replace(/-/g, "+").replace(/_/g, "/"); while (s.length % 4) s += "="; return Uint8Array.from(atob(s), c => c.charCodeAt(0)); };
const cat = (...a) => { const n = a.reduce((x, y) => x + y.length, 0), o = new Uint8Array(n); let p = 0; a.forEach(x => { o.set(x, p); p += x.length; }); return o; };
export const sha = async s => b64u(await crypto.subtle.digest("SHA-256", te.encode(s))).slice(0, 22);
const IST = () => new Date(Date.now() + 330 * 60000);
const ymd = d => d.toISOString().slice(0, 10);

// ---------- VAPID keys (made once, kept in KV; the private key never leaves the worker) ----------
async function vapid(env) {
  let k = await env.PUSH.get("vapid", "json");
  if (!k) {
    const kp = await crypto.subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
    k = { priv: await crypto.subtle.exportKey("jwk", kp.privateKey), pub: b64u(await crypto.subtle.exportKey("raw", kp.publicKey)) };
    await env.PUSH.put("vapid", JSON.stringify(k));
  }
  return k;
}
async function vapidHeader(env, endpoint) {
  const k = await vapid(env), aud = new URL(endpoint).origin;
  const h = b64u(te.encode(JSON.stringify({ typ: "JWT", alg: "ES256" })));
  const p = b64u(te.encode(JSON.stringify({ aud, exp: Math.floor(Date.now() / 1000) + 12 * 3600, sub: "mailto:support.proapps@gmail.com" })));
  const key = await crypto.subtle.importKey("jwk", k.priv, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
  const sig = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, te.encode(h + "." + p));
  return `vapid t=${h}.${p}.${b64u(sig)}, k=${k.pub}`;
}

// ---------- RFC 8291 payload encryption ----------
async function hkdf(salt, ikm, info, bits) {
  const k = await crypto.subtle.importKey("raw", ikm, "HKDF", false, ["deriveBits"]);
  return new Uint8Array(await crypto.subtle.deriveBits({ name: "HKDF", hash: "SHA-256", salt, info }, k, bits));
}
async function encrypt(sub, text) {
  const uaPub = unb64u(sub.keys.p256dh), auth = unb64u(sub.keys.auth);
  const as = await crypto.subtle.generateKey({ name: "ECDH", namedCurve: "P-256" }, true, ["deriveBits"]);
  const asPub = new Uint8Array(await crypto.subtle.exportKey("raw", as.publicKey));
  const uaKey = await crypto.subtle.importKey("raw", uaPub, { name: "ECDH", namedCurve: "P-256" }, false, []);
  const shared = new Uint8Array(await crypto.subtle.deriveBits({ name: "ECDH", public: uaKey }, as.privateKey, 256));
  const ikm = await hkdf(auth, shared, cat(te.encode("WebPush: info\0"), uaPub, asPub), 256);
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const cek = await hkdf(salt, ikm, te.encode("Content-Encoding: aes128gcm\0"), 128);
  const nonce = await hkdf(salt, ikm, te.encode("Content-Encoding: nonce\0"), 96);
  const key = await crypto.subtle.importKey("raw", cek, "AES-GCM", false, ["encrypt"]);
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv: nonce }, key, cat(te.encode(text), new Uint8Array([2]))));
  return cat(salt, new Uint8Array([0, 0, 16, 0]), new Uint8Array([asPub.length]), asPub, ct);
}
export async function send(env, sub, msg) {
  const body = await encrypt(sub, JSON.stringify(msg));
  const r = await fetch(sub.endpoint, { method: "POST", body, headers: {
    Authorization: await vapidHeader(env, sub.endpoint), "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream",
    TTL: "21600", Urgency: "high", Topic: topicOf(msg.tag) } });
  if (!(r.status >= 200 && r.status < 300) && env.PUSH) {
    // keep the push service's reason (no personal data: status, host and its error text)
    const why = (await r.text().catch(() => "")).slice(0, 300);
    await env.PUSH.put("lastErr", JSON.stringify({ code: r.status, host: new URL(sub.endpoint).host, why, len: body.length, tag: msg.tag, at: new Date().toISOString() }), { expirationTtl: 30 * 86400 }).catch(() => 0);
  }
  return r.status;
}

// ---------- subscriptions (called from the worker's fetch handler) ----------
const okSub = s => s && typeof s.endpoint === "string" && /^https:\/\//.test(s.endpoint) && s.endpoint.length < 1000 && s.keys && typeof s.keys.p256dh === "string" && typeof s.keys.auth === "string";
export async function pushApi(req, env, path) {
  if (!env.PUSH) return [{ error: "push storage not set up" }, 503];
  if (path === "/push/allotout") return [JSON.parse(await env.PUSH.get("allotout") || '{"ids":[]}')];
  if (path === "/push/key") return [{ key: (await vapid(env)).pub }];
  if (path === "/push/status") { // delivery counts for today (no personal data)
    const qd = new URL(req.url).searchParams.get("day"), day = /^\d{4}-\d\d-\d\d$/.test(qd || "") ? qd : ymd(IST()), o = {};
    for (const s of ["am", "mid", "pm"]) for (const t of ["mkt", "metal"]) { const e = await env.PUSH.get(`ev:${t}-${s}-${day}`, "json"); if (e) o[`${t}-${s}`] = { done: !!e.done, sent: e.sent, codes: e.codes }; }
    const k = await env.PUSH.get("kick", "json");
    const ipo = {};
    for (const k of (await env.PUSH.list({ prefix: "ev:", limit: 200 })).keys) {
      if (/^ev:(op|cl|up|al|ls|ipo)-/.test(k.name)) { const e = await env.PUSH.get(k.name, "json"); if (e && e.at && Date.now() - e.at < 3 * 864e5) ipo[k.name.slice(3)] = { sent: e.sent, codes: e.codes, at: new Date(e.at + 330 * 60000).toISOString().slice(0, 16) }; }
    }
    return [{ day, sent: o, ipo, lastErr: await env.PUSH.get("lastErr", "json"), now: IST().toISOString(), dataKick: k ? { on: !!env.GH_DISPATCH, last: k.data && new Date(k.data).toISOString(), code: k.dataCode, histCode: k.histCode } : { on: !!env.GH_DISPATCH } }];
  }
  if (req.method !== "POST") return [{ error: "use POST" }, 405];
  const body = await req.json().catch(() => ({}));
  if (!okSub(body.sub)) return [{ error: "bad subscription" }, 400];
  const id = "s:" + await sha(body.sub.endpoint);
  if (path === "/push/subscribe") {
    const types = TYPES.filter(t => !body.types || body.types[t] !== 0);
    await env.PUSH.put(id, JSON.stringify({ sub: { endpoint: body.sub.endpoint, keys: { p256dh: body.sub.keys.p256dh, auth: body.sub.keys.auth } }, types, t: Date.now() }));
    if (body.hello) await send(env, body.sub, { t: "✅ MarketVedaPro alerts are on", b: "Nifty & top movers at 9:20 AM, 1 PM and 3:45 PM\nGold & silver rates · IPO opens, last day, allotment", u: SITE, tag: "hello", k: "up" }).catch(() => 0);
    return [{ ok: true, types }];
  }
  if (path === "/push/test") { // a test alert to this phone only, at most once a minute
    const rec = await env.PUSH.get(id, "json");
    if (!rec) return [{ error: "not subscribed" }, 404];
    if (rec.tt && Date.now() - rec.tt < 60e3) return [{ error: "wait a minute" }, 429];
    rec.tt = Date.now(); await env.PUSH.put(id, JSON.stringify(rec));
    let L = {}; try { L = await (await fetch(LIVE + "?n=" + Date.now())).json(); } catch {}
    const n = (L.idx || {}).NIFTY, s = (L.idx || {}).SENSEX;
    const code = await send(env, rec.sub, { t: "Test alert from MarketVedaPro ✅", b: n && s ? `Notifications work. Nifty ${fx0(n.c)} (${pc(n.p)}) · Sensex ${fx0(s.c)} (${pc(s.p)})` : "Notifications work on this phone.", u: SITE, tag: "test" }).catch(() => 0);
    return [{ ok: code >= 200 && code < 300, code }];
  }
  if (path === "/push/alerts") return alertsApi(env, id, body);
  if (path === "/push/unsubscribe") { await env.PUSH.delete(id); await env.PUSH.delete("al:" + id.slice(2)); return [{ ok: true }]; }
  return [{ error: "not found" }, 404];
}

// ---------- price alerts ----------
// One small record per phone ("al:<phone>"): its waiting alerts and those already sent. The waiting ones are also kept in
// the record's metadata, so one list call reads everybody's alerts. [k, v, up]: k = NSE symbol or g24 / g22 / sv.
const GOLDK = { g24: ["Gold 24K (1 g)"], g22: ["Gold 22K (1 g)"], sv: ["Silver (1 kg)"] };
const okAlert = a => Array.isArray(a) && (GOLDK[a[0]] || /^[A-Z0-9&_-]{1,20}$/.test(a[0])) && +a[1] > 0 && +a[1] < 1e8;
const putAl = (env, id, a, h) => a.length || h.length ? env.PUSH.put("al:" + id, JSON.stringify({ a, h }), { metadata: { a }, expirationTtl: 180 * 86400 }) : env.PUSH.delete("al:" + id);
async function alertsApi(env, sid, body) {
  if (!(await env.PUSH.get(sid))) return [{ error: "not subscribed" }, 404];
  const id = sid.slice(2), old = await env.PUSH.get("al:" + id, "json") || { a: [], h: [] };
  const sent = (a, h) => h[0] === a[0] && h[1] === a[1];
  const a = (Array.isArray(body.alerts) ? body.alerts : []).filter(okAlert).slice(0, 10).map(x => [x[0], +(+x[1]).toFixed(2), x[2] ? 1 : 0]).filter(x => !old.h.some(h => sent(x, h)));
  if (JSON.stringify(a) !== JSON.stringify(old.a) || old.h.length) await putAl(env, id, a, []);
  return [{ ok: true, n: a.length, hit: old.h }]; // the app marks these as reached
}
export function alertPrices(v) { // the same approximate shop rate the app shows (shopEst in index.html)
  const o = {}, g = v.gold; for (const [s, r] of Object.entries(v.q || {})) o[s] = r[0];
  if (g && g.g24) { o.g24 = g.g24 / 10 / 1.03 * 1.015; o.g22 = o.g24 * 916 / 999; if (g.s) o.sv = g.s / 1.03 * 1.08; }
  return o;
}
export async function alertCron(env, snap = liveSnapshot, now = IST()) {
  const m = now.getUTCHours() * 60 + now.getUTCMinutes(), dow = now.getUTCDay();
  if (dow === 0 || dow === 6 || HOLIDAYS.includes(ymd(now)) || m < 9 * 60 + 16 || m > 15 * 60 + 34) return 0;
  const L = []; let cursor;
  do { const p = await env.PUSH.list({ prefix: "al:", cursor, limit: 1000 }); for (const k of p.keys) if (k.metadata && k.metadata.a && k.metadata.a.length) L.push([k.name.slice(3), k.metadata.a]); cursor = p.list_complete ? null : p.cursor; } while (cursor);
  if (!L.length) return 0;
  const P = alertPrices(await snap()), hit = ([k, v, up]) => P[k] != null && (up ? P[k] >= v : P[k] <= v), f = (k, v) => GOLDK[k] ? inr(v) : "₹" + (+v).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  let sent = 0;
  for (const [id, a] of L) {
    const H = a.filter(hit); if (!H.length) continue;
    if (sent >= 15) break; // the rest go out on the next run, two minutes later
    const rec = await env.PUSH.get("s:" + id, "json"); if (!rec) { await env.PUSH.delete("al:" + id); continue; }
    const one = x => `${GOLDK[x[0]] ? GOLDK[x[0]][0] : x[0]} ${x[2] ? "rose" : "fell"} to ${f(x[0], P[x[0]])}`, x = H[0], g = GOLDK[x[0]];
    const code = await send(env, rec.sub, { t: H.length > 1 ? `${H.length} price alerts reached` : one(x), b: H.length > 1 ? H.map(one).join("\n") : `Your alert: ${f(x[0], x[1])}`,
      u: SITE + (H.length > 1 ? "#alerts" : g ? "#gold" : "#stock-" + encodeURIComponent(x[0])), tag: "al-" + x[0], k: g ? "gold" : x[2] ? "up" : "down" }).catch(() => 0);
    sent++;
    if (goneCode(code)) { await env.PUSH.delete("al:" + id); continue; }
    if (!okCode(code)) continue; // try again on the next run
    const old = await env.PUSH.get("al:" + id, "json") || { h: [] };
    await putAl(env, id, a.filter(y => !H.includes(y)), [...old.h, ...H.map(y => [y[0], y[1], +P[y[0]].toFixed(2), Date.now()])].slice(-20));
  }
  return sent;
}

// ---------- what to send ----------
const inr = v => "₹" + Math.round(+v).toLocaleString("en-IN");
const fx0 = v => (+v).toLocaleString("en-IN", { maximumFractionDigits: 0 });
const pc = v => (v >= 0 ? "+" : "−") + Math.abs(+v).toFixed(2) + "%";
const short = n => String(n).replace(/ (Ltd|Limited)\.?$/i, "");
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const dmy = d => d.getUTCDate() + " " + MON[d.getUTCMonth()]; // "16 Dec", as the data file writes IPO dates
function daysSince(dm, now) { // "18 Dec" -> whole days from that date to today (IST), picking the nearest year
  const [d, m] = String(dm || "").split(" "), mi = MON.indexOf(m);
  if (!(+d) || mi < 0) return null;
  let best = null;
  for (const y of [now.getUTCFullYear() - 1, now.getUTCFullYear(), now.getUTCFullYear() + 1]) {
    const n = Math.round((Date.parse(ymd(now)) - Date.UTC(y, mi, +d)) / 864e5);
    if (best === null || Math.abs(n) < Math.abs(best)) best = n;
  }
  return best;
}

const SLOTS = [ // [slot, from (IST minutes), to, data must be at least this fresh (IST minutes)]
  ["am", 9 * 60 + 20, 10 * 60 + 45, 9 * 60 + 15],
  ["mid", 13 * 60, 14 * 60 + 30, 12 * 60 + 45],
  ["pm", 15 * 60 + 45, 17 * 60 + 30, 15 * 60 + 30],
];
const TITLE = { am: "Market open", mid: "Midday", pm: "Market closed" };


// close of the session before the latest one (Yahoo's chartPreviousClose can point a day too far back)
async function yPrev(sym, m, UA0) {
  try {
    const j = await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=10d&interval=1d`, { headers: { "User-Agent": UA0 } })).json();
    const r = j.chart.result[0], off = r.meta.gmtoffset ?? 19800, ts = r.timestamp, cs = r.indicators.quote[0].close;
    const day = t => new Date((t + off) * 1000).toISOString().slice(0, 10), last = day(m.regularMarketTime || ts[ts.length - 1]);
    // the newest daily bar before today; Yahoo sometimes leaves its close empty, and skipping it would compare with
    // the session before (a 2-day change). Then use the 1-day chart's previous close, which is that session's close.
    let pv = null, pvDay = null, lastBar = null; ts.forEach((t, i) => { const d = day(t); if (d < last) { lastBar = d; if (cs[i] != null) { pv = cs[i]; pvDay = d; } } });
    const prevWk = (() => { const d = new Date(last + "T00:00:00Z"); do d.setUTCDate(d.getUTCDate() - 1); while (d.getUTCDay() === 0 || d.getUTCDay() === 6); return d.toISOString().slice(0, 10); })();
    if (pv && pvDay === lastBar && lastBar >= prevWk) return pv;  // a gap (missing bar or a holiday) -> ask the 1-day chart
    if (m.chartPreviousClose && m.dataGranularity !== "1d") return m.chartPreviousClose;
    try { const k = (await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=1d&interval=5m`, { headers: { "User-Agent": UA0 } })).json()).chart.result[0].meta; if (k.chartPreviousClose) return k.chartPreviousClose; } catch {}
    if (pv) return pv;
  } catch {}
  return m.chartPreviousClose ?? m.previousClose;
}
async function yIdx() {
  const out = {};
  for (const [k, sym] of [["NIFTY", "^NSEI"], ["SENSEX", "^BSESN"], ["BANKNIFTY", "^NSEBANK"]]) {
    try {
      const j = await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=1d&interval=5m`, { headers: { "User-Agent": "Mozilla/5.0" } })).json();
      const m = j.chart.result[0].meta, c = m.regularMarketPrice, pv = await yPrev(sym, m, "Mozilla/5.0");
      if (!c || !pv) continue;
      const today = ymd(new Date((m.regularMarketTime + 330 * 60) * 1000)) === ymd(IST());
      out[k] = { c: +c.toFixed(2), p: +((c / pv - 1) * 100).toFixed(2), today };
    } catch {}
  }
  return out;
}

// ---------- start the GitHub data updates on time (GitHub's own schedule skips many runs) ----------
async function dispatch(env, wf, inputs) {
  const r = await fetch(`https://api.github.com/repos/marketvedapro/marketvedapro/actions/workflows/${wf}/dispatches`, {
    method: "POST", body: JSON.stringify({ ref: "main", inputs }),
    headers: { Authorization: "Bearer " + env.GH_DISPATCH, Accept: "application/vnd.github+json", "User-Agent": "marketvedapro-data", "Content-Type": "application/json" } });
  return r.status;
}
export async function dataKick(env) {
  if (!env.GH_DISPATCH || !env.PUSH) return;
  const now = IST(), day = ymd(now), m = now.getUTCHours() * 60 + now.getUTCMinutes(), dow = now.getUTCDay();
  if (dow === 0 || dow === 6 || HOLIDAYS.includes(day)) return;
  const st = await env.PUSH.get("kick", "json") || {};
  const due = (k, gap) => !st[k] || Date.now() - st[k] >= gap * 60e3 - 30e3;
  let changed = false;
  // market data about once an hour, 09:05–16:10 IST (prices themselves come from /live)
  if (m >= 9 * 60 + 5 && m <= 16 * 60 + 10 && due("data", 60)) { st.data = Date.now(); st.dataCode = await dispatch(env, "data.yml", {}).catch(() => 0); changed = true; }
  // chart history about once an hour in market hours; the full daily history once after the close
  if (m >= 9 * 60 + 10 && m <= 15 * 60 + 55 && due("hist", 60)) { st.hist = Date.now(); st.histCode = await dispatch(env, "history.yml", { mode: "intra" }).catch(() => 0); changed = true; }
  if (m >= 16 * 60 + 15 && m <= 17 * 60 && st.histDay !== day) { st.histDay = day; st.histDayCode = await dispatch(env, "history.yml", { mode: "intra,daily" }).catch(() => 0); changed = true; }
  // evening: company figures, logos and fundamentals once a day
  if (m >= 19 * 60 + 5 && m <= 20 * 60 && st.eveDay !== day) { st.eveDay = day; st.eveCode = [await dispatch(env, "data.yml", { fundamentals: "true" }).catch(() => 0), await dispatch(env, "history.yml", { mode: "info,logos" }).catch(() => 0)]; changed = true; }
  if (changed) await env.PUSH.put("kick", JSON.stringify(st));
}

async function marketEvents(env, L, now, force) {
  const day = ymd(now), m = now.getUTCHours() * 60 + now.getUTCMinutes(), dow = now.getUTCDay();
  if (!force && (dow === 0 || dow === 6 || HOLIDAYS.includes(day) || (L.hol || []).includes(day))) return [];  // L.hol: NSE holiday list from the data job
  const S = force ? SLOTS.find(x => x[0] === force) : SLOTS.find(([, a, b]) => m >= a && m < b);
  if (!S || !L.t) return [];
  const [slot, , , fresh] = S;
  const dt = new Date(Date.parse(L.t) + 330 * 60000); // data time in IST
  const late = !force && ymd(dt) !== day || dt.getUTCHours() * 60 + dt.getUTCMinutes() < fresh;
  // Site data late (GitHub skipped runs): take the indices straight from the exchange feed instead.
  let I = L.idx || {};
  if (late) { I = await yIdx(); if (!I || !I.NIFTY || !I.NIFTY.today) return []; }
  const n = I.NIFTY, s = I.SENSEX, bk = I.BANKNIFTY;
  if (!n || !s) return [];
  // an unexpected holiday: prices exactly as at the last close we reported
  const last = await env.PUSH.get("lastClose", "json");
  if (slot === "am" && !force && last && last.day !== day && last.c === n.c && last.p === n.p) return [];
  if (slot === "pm" && !force) await env.PUSH.put("lastClose", JSON.stringify({ day, c: n.c, p: n.p }));
  const st = (late ? [] : L.stocks || []).filter(x => x && isFinite(x.p) && x.c > 0);
  let g = null, l = null; for (const x of st) { if (!g || x.p > g.p) g = x; if (!l || x.p < l.p) l = x; }
  const mv = x => `${String(x.n || x.s).replace(/ (Ltd|Limited)\.?$/i, "").slice(0, 26)} ${pc(x.p)}`;
  const out = [{
    id: `mkt-${slot}-${day}`, type: "mkt",
    t: `${n.p >= 0 ? "📈" : "📉"} Nifty ${fx0(n.c)} ${n.p >= 0 ? "▲" : "▼"} ${Math.abs(n.p).toFixed(2)}% · ${TITLE[slot]}`,
    b: [`Sensex ${fx0(s.c)} ${s.p >= 0 ? "▲" : "▼"} ${Math.abs(s.p).toFixed(2)}%${bk ? ` · Bank Nifty ${bk.p >= 0 ? "▲" : "▼"} ${Math.abs(bk.p).toFixed(2)}%` : ""}`,
      [g ? "🟢 " + mv(g) : "", l ? "🔴 " + mv(l) : ""].filter(Boolean).join("   ")].filter(Boolean).join("\n"),
    u: SITE + "#markets", k: n.p >= 0 ? "up" : "down",
    a: [{ a: "movers", t: "Top movers", u: SITE + "#markets" }, { a: "watch", t: "My watchlist", u: SITE + "#watch" }],
  }];
  const G = late && ymd(dt) !== day ? null : L.gold;
  if (G && G.g24) {
    const prev = await env.PUSH.get("metalPrev", "json"), ch = (a, b) => b ? (a >= b ? " ▲ " : " ▼ ") + inr(Math.abs(a - b)) : "";
    const since = prev && prev.day === day ? ` since ${prev.slot === "am" ? "morning" : "midday"}` : "";
    out.push({
      id: `metal-${slot}-${day}`, type: "metal",
      t: `🪙 Gold 24K ${inr(G.g24 / 10)}/g${prev && prev.day === day && prev.g ? (G.g24 >= prev.g ? " ▲ " : " ▼ ") + inr(Math.abs(G.g24 - prev.g) / 10) : ""} · ${{ am: "Morning", mid: "Midday", pm: "Evening" }[slot]} rates`,
      k: "gold", a: [{ a: "gold", t: "City-wise rates", u: SITE + "#gold" }],
      b: [`24K ${inr(G.g24 / 10)}/g · 22K ${inr((G.g22 || Math.round(G.g24 * 916 / 999)) / 10)}/g · 10 g 24K ${inr(G.g24)} (incl. GST)${prev && prev.day === day ? ch(G.g24, prev.g) + since : ""}`, G.s ? `Silver ${inr(G.s)}/kg${prev && prev.day === day && prev.s ? ch(G.s, prev.s) + since : ""}` : ""].filter(Boolean).join("\n"),
      u: SITE + "#gold",
      after: () => env.PUSH.put("metalPrev", JSON.stringify({ day, slot, g: G.g24, s: G.s })),
    });
  }
  return out;
}

const regShort = r => String(r || "the registrar").replace(/\s*(private|pvt\.?|limited|ltd\.?|india|services|technologies|financial|corporate)\b\.?/gi, "").replace(/\s+/g, " ").trim() || "the registrar";
// IPOs whose allotment is due (closed, allotment date today or up to 2 days back, no alert yet): is it on the registrar yet?
async function allotOnRegistrar(env, L, now) {
  const pub = {}, lists = {}, out = {};
  for (const i of L.ipos || []) {
    if (!i.reg || !i.allot || !(i.st === "closed" || i.st === "allot")) continue;
    const ad = daysSince(i.allot, now), cd = daysSince(i.close, now);
    if (ad == null || ad < -1 || ad > 2 || (cd != null && cd < 1)) continue; // from the day after closing, until 2 days after the allotment date
    if ((await env.PUSH.get("ev:al-" + ik(i), "json"))?.done) { if (ad >= 0) out[i.id] = 1; continue; }
    pub[ik(i)] = await onRegistrar(i.reg, i.n, lists);
    if (pub[ik(i)] === true && ad >= 0) out[i.id] = 1;
  }
  // the app reads this list to show the IPO under "Allotted" as soon as the registrar has the results
  await env.PUSH.put("allotout", JSON.stringify({ at: new Date().toISOString(), ids: Object.keys(out) }), { expirationTtl: 3 * 86400 }).catch(() => 0);
  return pub;
}
// one key per company, whichever source named the issue (ids differ between data sources)
const ik = i => String(i.n || i.id).toLowerCase().replace(/\b(limited|ltd|ipo|the)\b/g, "").replace(/[^a-z0-9]/g, "").slice(0, 16) || i.id;
function ipoEvents(L, now, pub = {}) {
  const m = now.getUTCHours() * 60 + now.getUTCMinutes();
  if (m >= 90 && m < 8 * 60 + 30) return []; // nothing between 1:30 AM and 8:30 AM
  const day = m >= 8 * 60 + 30 && m < 21 * 60; // 9 PM to 1:30 AM: only "allotment is out" (registrars often post results late at night)
  const td = dmy(now), out = [];
  for (const i of L.ipos || []) {
    const sub = i.sub != null ? ` · ${(+i.sub).toFixed(2)}x subscribed` : "", pr = i.pr || "";
    if (day && i.open === td && i.st === "open") out.push({ id: `op-${ik(i)}-${td}`, old: `op-${i.id}-${td}`, type: "ipo", t: `🚀 ${short(i.n)} IPO opens today`, k: "ipo", a: [{ a: "ipo", t: "IPO details", u: SITE + "#ipo=" + encodeURIComponent(i.id) }], b: `${i.t === "SME" ? (i.seg || "SME") : "Mainboard"} · ${pr}${i.gmp != null && i.gmp > 0 ? ` · Buzz +₹${i.gmp}` : ""} · closes ${i.close}`, u: SITE + "#ipo=" + encodeURIComponent(i.id) });
    if (day && i.close === td && i.st === "open" && m < 17 * 60) out.push({ id: `cl-${ik(i)}-${td}`, old: `cl-${i.id}-${td}`, type: "ipo", t: `⏰ Last day: ${short(i.n)} IPO closes today`, k: "urgent", sticky: 1, a: [{ a: "ipo", t: "Apply details", u: SITE + "#ipo=" + encodeURIComponent(i.id) }], b: `Last day to bid. Approve the UPI mandate in your bank app before 5 PM.${sub}`, u: SITE + "#ipo=" + encodeURIComponent(i.id) });
    // IPO closed: the final subscription, once, from the evening it closes (NSE posts the last figures by about 5:10 PM);
    // if that evening was missed, the next morning until noon
    const cdays = daysSince(i.close, now), fin = /\b(1[7-9]|2\d):\d\d/.test(i.catT || "") && String(i.catT).includes(String(i.close).split(" ")[0]);
    if (i.sub != null && ((cdays === 0 && (m >= 19 * 60 || (fin && m >= 17 * 60 + 15)) && day) || (cdays === 1 && m < 12 * 60))) {
      const c = i.cat || {}, x = v => v != null ? (+v).toFixed(2) + "x" : null;
      const parts = [["QIB", c.q], ["NII", c.n], ["Retail", c.r]].filter(([, v]) => v != null).map(([k, v]) => `${k} ${x(v)}`);
      out.push({ id: `sc-${ik(i)}`, old: `sc-${i.id}`, type: "ipo", t: `📊 ${short(i.n)} IPO closed · ${x(i.sub)} subscribed`, k: "ipo", a: [{ a: "ipo", t: "See subscription", u: SITE + "#ipo=" + encodeURIComponent(i.id) }],
        b: `${parts.length ? parts.join(" · ") + ". " : ""}${i.allot ? `Allotment ${i.allot}` : ""}${i.list ? `, listing ${i.list}` : ""}.`.replace(/^\./, "").trim(), u: SITE + "#ipo=" + encodeURIComponent(i.id) });
    }
    const tmr = dmy(new Date(now.getTime() + 864e5));
    if (day && i.open === tmr && i.st === "upcoming" && m >= 18 * 60) out.push({ id: `up-${ik(i)}-${td}`, old: `up-${i.id}-${td}`, type: "ipo", t: `🗓️ ${short(i.n)} IPO opens tomorrow`, k: "ipo", a: [{ a: "ipo", t: "IPO details", u: SITE + "#ipo=" + encodeURIComponent(i.id) }], b: `${i.t === "SME" ? "SME" : "Mainboard"} · ${pr}${i.lot ? ` · lot ${i.lot} shares` : ""} · closes ${i.close}`, u: SITE + "#ipo=" + encodeURIComponent(i.id) });
    const ad = daysSince(i.allot, now);
    // "allotment is out": ONLY when the registrar's own site lists the IPO (checked every 2 minutes).
    // No date-based guesses at all: if the registrar can't be read or doesn't list it, no alert.
    const p = pub[ik(i)];
    if (p === true && ad != null && ad >= 0) // never before the allotment date (registrars list some IPOs early)
      out.push({ id: `al-${ik(i)}`, old: `al-${i.id}`, type: "ipo", t: `🎯 ${short(i.n)} allotment is out`, k: "allot", sticky: 1, a: [{ a: "allot", t: "Check allotment", u: SITE + "#allot=" + encodeURIComponent(i.id) }],
        b: p === true ? `Results are out now on ${regShort(i.reg)}. Tap to check if you got shares${i.list ? ` · lists ${i.list}` : ""}.` : `Lists ${i.list}. Tap to check allotment for everyone in your family.`, u: SITE + "#allot=" + encodeURIComponent(i.id) });
    if (day && i.list === td && m < 11 * 60) out.push({ id: `ls-${ik(i)}-${td}`, old: `ls-${i.id}-${td}`, type: "ipo", t: `🔔 ${short(i.n)} lists today at 10 AM`, k: "ipo", a: [{ a: "ipo", t: "Listing price", u: SITE + "#ipo=" + encodeURIComponent(i.id) }], b: `Price band ${pr}. Listing at 10 AM.`, u: SITE + "#ipo=" + encodeURIComponent(i.id) });
  }
  return out;
}

// ---------- sending ----------
// Push "Topic" header: base64url text of at most 32 characters. Apple's push service also rejects
// (400 BadWebPushTopic) any length that isn't a valid base64 length (length % 4 === 1, e.g. 17 or 25).
function topicOf(tag) { let t = String(tag || "mvp").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 32) || "mvp"; if (t.length % 4 === 1) t = t.length === 32 ? t.slice(0, 31) : t + "0"; return t.length % 4 === 1 ? t.slice(0, -1) : t; }
const okCode = c => c >= 200 && c < 300, goneCode = c => c === 404 || c === 410;
async function broadcast(env, ev, budget) {
  const key = "ev:" + ev.id, st = await env.PUSH.get(key, "json") || {};
  if (st.done && !(st.sent === 0 && st.codes && Object.keys(st.codes).every(c => c === "400") && !st.retried)) return budget;
  const retried = st.done ? 1 : st.retried || 0; if (st.done) { delete st.done; delete st.cursor; st.sent = 0; st.codes = {}; }
  const msg = { t: ev.t, b: ev.b, u: ev.u, tag: ev.id, k: ev.k, a: ev.a, sticky: ev.sticky };
  let cursor = st.cursor, sent = st.sent || 0; const codes = st.codes || {};
  while (budget > 0) {
    const page = await env.PUSH.list({ prefix: "s:", cursor, limit: Math.min(budget, 1000) });
    for (const k of page.keys) {
      const rec = await env.PUSH.get(k.name, "json"); budget--;
      if (!rec || !(rec.types || TYPES).includes(ev.type)) continue;
      let code = await send(env, rec.sub, msg).catch(() => 0);
      if (code === 400 || code === 413) { await new Promise(r => setTimeout(r, 1500)); code = await send(env, rec.sub, { t: msg.t, b: msg.b, u: msg.u, tag: msg.tag, k: msg.k }).catch(() => 0); }
      codes[code] = (codes[code] || 0) + 1;
      // 403 from Google's push service = made with an old key; it can never be delivered (the app re-subscribes when opened)
      if (okCode(code)) sent++; else if (goneCode(code) || (code === 403 && /fcm\.googleapis\.com/.test(rec.sub?.endpoint || ""))) await env.PUSH.delete(k.name);
    }
    if (page.list_complete) {
      await env.PUSH.put(key, JSON.stringify({ done: true, sent, codes, retried, at: Date.now() }), { expirationTtl: 20 * 86400 });
      if (ev.after) await ev.after();
      break;
    }
    cursor = page.cursor;
    if (budget <= 0) await env.PUSH.put(key, JSON.stringify({ cursor, sent, codes, retried }), { expirationTtl: 3 * 86400 });
  }
  return budget;
}


// one notification for several IPO alerts of the same moment
function digestText(fresh) {
  const kind = e => e.id.split("-")[0], kinds = [...new Set(fresh.map(kind))], n = fresh.length;
  const name = e => e.t.replace(/^\S+\s+/, "").replace(/^Last day:\s*/, "").replace(/\s+(IPO )?(closes today|opens today|opens tomorrow|allotment is out|lists today at 10 AM)$/, "").replace(/ IPO$/, "");
  const T = { cl: `⏰ Last day for ${n} IPOs`, op: `🚀 ${n} IPOs open today`, up: `🗓️ ${n} IPOs open tomorrow`, al: `🎯 Allotment out for ${n} IPOs`, ls: `🔔 ${n} IPOs list today` };
  const tail = { cl: "Approve the UPI mandate in your bank app before 5 PM.", al: "Tap to check allotment for everyone in your family.", ls: "Listing at 10 AM." };
  if (kinds.length === 1) return { t: T[kinds[0]], b: [fresh.slice(0, 5).map(name).join(" · ") + (n > 5 ? ` +${n - 5} more` : ""), tail[kinds[0]] || ""].filter(Boolean).join("\n") };
  return { t: `🔔 ${n} IPO updates today`, b: fresh.slice(0, 6).map(e => e.t).join("\n") };
}

export async function pushCron(env) {
  if (!env.PUSH) return;
  let L; try { L = await (await fetch(LIVE + "?n=" + Date.now(), { cf: { cacheTtl: 0 } })).json(); } catch { return; }
  const now = IST(), mm = now.getUTCHours() * 60 + now.getUTCMinutes();
  // In an update window, lay live NSE prices over the site file (which waits on GitHub).
  if (SLOTS.some(([, a, b]) => mm >= a && mm < b)) {
    try {
      const v = await liveSnapshot();
      if (Object.keys(v.q || {}).length > 500) {
        for (const x of L.stocks || []) { const r = v.q[x.s]; if (r) { x.c = r[0]; x.p = r[1]; } }
        L.idx = { ...(L.idx || {}) };
        for (const [k, r] of Object.entries(v.idx || {})) L.idx[k] = { ...(L.idx[k] || {}), c: r.c, p: r.p };
        if (v.gold) L.gold = v.gold;
        L.t = v.t;
      }
    } catch {}
  }
  let budget = PER_RUN;
  for (const ev of await marketEvents(env, L, now)) { if (budget <= 0) break; budget = await broadcast(env, ev, budget); }
  // IPO alerts: several at once go out as one notification, not a burst
  const fresh = [];
  let pub = {}; try { pub = await allotOnRegistrar(env, L, now); } catch {}
  for (const e of ipoEvents(L, now, pub)) {
    const st = await env.PUSH.get("ev:" + e.id, "json"), so = e.old && e.old !== e.id ? await env.PUSH.get("ev:" + e.old, "json") : null;
    if (!(st && st.done) && !(so && so.done)) fresh.push(e);
  }
  if (fresh.length >= 2) {
    const id = "ipo-" + ymd(now) + "-" + await sha(fresh.map(e => e.id).sort().join("|"));
    const hot = fresh.some(e => e.k === "urgent" || e.k === "allot");
    const ev = { id, type: "ipo", k: hot ? (fresh.find(e => e.k === "urgent") ? "urgent" : "allot") : "ipo", sticky: hot ? 1 : 0,
      ...digestText(fresh), u: SITE + (fresh.every(e => e.k === "allot") ? "#allot" : "#ipos"),
      a: [{ a: "ipo", t: "IPO details", u: SITE + "#ipos" }].concat(fresh.some(e => e.k === "allot") ? [{ a: "allot", t: "Check allotment", u: SITE + "#allot" }] : []),
      after: () => Promise.all(fresh.map(e => env.PUSH.put("ev:" + e.id, JSON.stringify({ done: true, via: id, at: Date.now() }), { expirationTtl: 20 * 86400 }))) };
    if (budget > 0) await broadcast(env, ev, budget);
  } else for (const ev of fresh) { if (budget <= 0) break; budget = await broadcast(env, ev, budget); }
}
export { ipoEvents as _ipoEvents };
