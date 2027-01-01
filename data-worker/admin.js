// Visitor counts, feedback and the owner's admin view. No names, IPs or tracking cookies are stored:
// each phone/browser sends a random id once a day (made on the device, kept only in its own storage).
//   POST /v            {d, n, a, o, r}            -> one visitor record per device per day (KV key metadata)
//   POST /fb           {m, s?, c?, p?, v?}        -> stores feedback, alerts the owner's phone
//   GET  /admin/stats  (header X-Admin-Key)       -> visitors per day + latest feedback
//   POST /admin/fbdel  (X-Admin-Key) {k}          -> deletes one feedback
//   POST /admin/phone  (X-Admin-Key) {sub}        -> this phone gets a notification for each new feedback
import { send, sha } from "./push.js";
import { greetAdmin } from "./greet.js";

const SITE = "https://marketvedapro.com/";
const IST = () => new Date(Date.now() + 330 * 60000);
const ymd = d => d.toISOString().slice(0, 10);
const clean = (s, n) => String(s == null ? "" : s).replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, n);
const RATE = new Map(); // per-isolate limit for feedback, by a hash of the address (never stored)

// The owner signs in to the app (Supabase Auth); the database says whether that login is the admin
// (support.proapps@gmail.com, confirmed). The ADMIN_KEY secret still works as a fallback.
const SB_URL = "https://abepvnyunreausmanvum.supabase.co", SB_KEY = "sb_publishable_bZ2ym_CembVZ_B2tY7K8ig_jyEqvK9I";
const OK = new Map();
async function sbAdmin(tok) {
  const h = await sha("t|" + tok), c = OK.get(h);
  if (c && c.exp > Date.now()) return c.ok;
  let ok = false;
  try {
    const r = await fetch(SB_URL + "/rest/v1/rpc/marketvedapro_is_admin", { method: "POST", headers: { apikey: SB_KEY, Authorization: "Bearer " + tok, "Content-Type": "application/json" }, body: "{}" });
    ok = r.ok && (await r.json()) === true;
  } catch { ok = false; }
  OK.set(h, { ok, exp: Date.now() + 5 * 60e3 }); if (OK.size > 200) OK.clear();
  return ok;
}
async function isAdmin(req, env) {
  const au = req.headers.get("Authorization") || "";
  if (/^Bearer [\w-]+\.[\w-]+\.[\w-]+$/.test(au) && await sbAdmin(au.slice(7))) return true;
  const k = req.headers.get("X-Admin-Key") || "";
  if (!env.ADMIN_KEY || !k) return false;
  const [a, b] = await Promise.all([sha("mvp-admin|" + k), sha("mvp-admin|" + env.ADMIN_KEY)]);
  let d = a.length ^ b.length; for (let i = 0; i < a.length; i++) d |= a.charCodeAt(i) ^ (b.charCodeAt(i) || 0);
  return d === 0;
}

export async function adminApi(req, env, path) {
  if (!env.PUSH) return [{ error: "storage not ready" }, 503];

  if (path === "/v" && req.method === "POST") {
    const b = await req.json().catch(() => ({}));
    if (!/^[a-f0-9]{16,32}$/.test(b.d || "")) return [{ ok: false }, 400];
    const day = ymd(IST());
    const ref = clean(b.r, 40).toLowerCase().replace(/^www\./, "");
    const meta = { n: b.n ? 1 : 0, a: b.a ? 1 : 0, o: ["ios", "android", "desktop"].includes(b.o) ? b.o : "other", r: /^[a-z0-9.-]{3,40}$/.test(ref) && !/marketvedapro/.test(ref) ? ref : "" };
    await env.PUSH.put(`u:${day}:${b.d}`, "", { metadata: meta, expirationTtl: 100 * 86400 });
    return [{ ok: true }];
  }

  if (path === "/fb" && req.method === "POST") {
    const b = await req.json().catch(() => ({}));
    const m = clean(b.m, 1500);
    if (m.length < 3) return [{ error: "Please write a little more." }, 400];
    const ip = await sha("ip|" + (req.headers.get("CF-Connecting-IP") || ""));
    const r = RATE.get(ip) || [];
    const recent = r.filter(t => Date.now() - t < 3600e3);
    if (recent.length >= 5) return [{ error: "Thanks! You've sent a lot of feedback in the last hour. Please try again later." }, 429];
    RATE.set(ip, [...recent, Date.now()]);
    const ts = Date.now(), k = `fb:${String(1e13 - ts).padStart(13, "0")}:${(await sha(ts + m)).slice(0, 6)}`;
    const rec = { m, s: [1, 2, 3, 4, 5].includes(+b.s) ? +b.s : null, c: clean(b.c, 120), p: clean(b.p, 40), v: clean(b.v, 20), o: clean(b.o, 10), at: ts };
    await env.PUSH.put(k, JSON.stringify(rec), { metadata: { s: rec.s, at: ts }, expirationTtl: 400 * 86400 });
    // tell the owner's phone(s)
    const ph = (await env.PUSH.get("admin:phones", "json")) || [];
    for (const id of ph) {
      const s = await env.PUSH.get(id, "json");
      if (s && s.sub) await send(env, s.sub, { t: `💬 New feedback${rec.s ? " · " + "★".repeat(rec.s) : ""}`, b: m.slice(0, 180), u: SITE + "admin/", tag: "fb-" + ts, k: "ipo" }).catch(() => 0);
    }
    return [{ ok: true }];
  }

  if (!path.startsWith("/admin/")) return [{ error: "not found" }, 404];
  if (!(await isAdmin(req, env))) { await new Promise(r => setTimeout(r, 800)); return [{ error: "Not allowed. Sign in to the app with the admin email." }, 401]; }

  if (path === "/admin/stats") {
    const days = Math.min(60, Math.max(1, +new URL(req.url).searchParams.get("days") || 30));
    const now = IST();
    // all days at once: one after the other took over 7 seconds
    const out = await Promise.all(Array.from({ length: days }, async (_, i) => {
      const day = ymd(new Date(now - i * 864e5));
      let cur, n = 0, nw = 0, app = 0; const os = {}, ref = {};
      do {
        const l = await env.PUSH.list({ prefix: `u:${day}:`, cursor: cur });
        for (const k of l.keys) { const m = k.metadata || {}; n++; nw += m.n || 0; app += m.a || 0; os[m.o || "other"] = (os[m.o || "other"] || 0) + 1; if (m.r) ref[m.r] = (ref[m.r] || 0) + 1; }
        cur = l.list_complete ? null : l.cursor;
      } while (cur);
      return { day, visitors: n, new: nw, app, os, ref };
    }));
    const fb = [], l = await env.PUSH.list({ prefix: "fb:", limit: 100 });
    for (const k of l.keys) { const v = await env.PUSH.get(k.name, "json"); if (v) fb.push({ k: k.name, ...v }); }
    const subs = (await env.PUSH.list({ prefix: "s:", limit: 1000 })).keys.length;
    return [{ days: out, feedback: fb, alertsOn: subs, phones: ((await env.PUSH.get("admin:phones", "json")) || []).length }];
  }

  if (path === "/admin/greets" || path === "/admin/greet" || path === "/admin/greetdel") return greetAdmin(req, env, path);

  if (path === "/admin/fbdel" && req.method === "POST") {
    const b = await req.json().catch(() => ({}));
    if (!/^fb:\d{13}:[A-Za-z0-9_-]{1,8}$/.test(b.k || "")) return [{ error: "bad key" }, 400];
    await env.PUSH.delete(b.k);
    return [{ ok: true }];
  }

  if (path === "/admin/phone" && req.method === "POST") {
    const b = await req.json().catch(() => ({}));
    if (!b.sub || !/^https:\/\//.test(b.sub.endpoint || "")) return [{ error: "Turn on notifications on this phone first." }, 400];
    const id = "s:" + await sha(b.sub.endpoint);
    if (!(await env.PUSH.get(id))) return [{ error: "Turn on notifications in the app on this phone first." }, 400];
    const ph = new Set((await env.PUSH.get("admin:phones", "json")) || []);
    if (b.off) ph.delete(id); else ph.add(id);
    await env.PUSH.put("admin:phones", JSON.stringify([...ph].slice(-5)));
    if (!b.off) await send(env, b.sub, { t: "✅ Feedback alerts are on", b: "This phone will get a notification for each new feedback.", u: SITE + "admin/", tag: "adm", k: "up" }).catch(() => 0);
    return [{ ok: true, on: !b.off }];
  }
  return [{ error: "not found" }, 404];
}
