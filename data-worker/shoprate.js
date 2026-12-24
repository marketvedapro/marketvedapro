// City jewellery-shop gold & silver rates (the rate shops put on their board each morning).
// Fetched twice a day, ~10:00 and ~15:00 IST, from a licensed data feed when its key is set
// (worker secret SHOPRATE_KEY). Without the key nothing is fetched and the app shows no shop rate.
export const SHOP_CITIES = ["Hyderabad", "Vijayawada", "Visakhapatnam", "Bengaluru", "Chennai", "Mumbai", "Delhi", "Kolkata"];
const BASE = "https://api.apiexpress.in/v1/commodity/";
const API = BASE + "gold";
// While TRIAL is true only Hyderabad is fetched, and the app is never given the numbers:
// they show only under "trial" in /shoprate?city= so they can be compared first.
const TRIAL = true;
const ist = () => new Date(Date.now() + 330 * 60000);
const n = v => { const x = parseFloat(String(v ?? "").replace(/[₹,\s]/g, "")); return isFinite(x) && x > 0 ? x : null; };

async function fetchCity(env, city) {
  const r = await fetch(`${API}?city=${encodeURIComponent(city)}`, { headers: { Authorization: `Bearer ${env.SHOPRATE_KEY}`, Accept: "application/json" } });
  if (!r.ok) throw new Error("feed " + r.status);
  const j = await r.json(); const d = j.data || j;
  let g24 = n(d.gold_24k), g22 = n(d.gold_22k), s = n(d.silver);
  if (!g24) throw new Error("no 24K");
  // normalise: per gram for gold, per kg for silver
  if (g24 > 40000) { g24 /= 10; if (g22) g22 /= 10; }
  if (s && s < 2000) s *= 1000;
  return { city, g24: Math.round(g24), g22: g22 ? Math.round(g22) : null, s: s ? Math.round(s) : null,
    gst: !!d.gst_included, src: "apiexpress.in", srcAt: d.updated || null, at: new Date().toISOString() };
}

async function trialFetch(env) {
  const out = { at: new Date().toISOString() };
  for (const m of ["gold", "silver"]) {
    try {
      const r = await fetch(`${BASE}${m}?city=Hyderabad`, { headers: { Authorization: `Bearer ${env.SHOPRATE_KEY}`, Accept: "application/json" } });
      const j = await r.json().catch(() => null), d = (j && j.data) || j || {};
      out[m] = { http: r.status, g24: n(d.gold_24k), g22: n(d.gold_22k), s: n(d.silver), gst: d.gst_included ?? null, fields: Object.keys(d).slice(0, 20) };
    } catch (e) { out[m] = { err: String(e.message).slice(0, 80) }; }
  }
  await env.PUSH.put("shop:trial", JSON.stringify(out), { expirationTtl: 86400 * 14 });
}

// called from the 2-minute cron: runs once per slot
export async function shopRateCron(env) {
  if (!env.SHOPRATE_KEY || !env.PUSH) return;
  const t = ist(), m = t.getUTCHours() * 60 + t.getUTCMinutes(), wd = t.getUTCDay();
  let slot = m >= 600 && m < 615 ? "am" : m >= 900 && m < 915 ? "pm" : null;
  // first run after the key is added: fetch once straight away, whatever the time
  if (!slot && !(await env.PUSH.get(TRIAL ? "shop:trial" : "shop:hyderabad")) && !(await env.PUSH.get("shop:firsttry"))) { slot = "first"; await env.PUSH.put("shop:firsttry", "1", { expirationTtl: 3600 }); }
  if (!slot) return;
  const day = t.toISOString().slice(0, 10), flag = `shop:ran:${day}:${slot}`;
  if (await env.PUSH.get(flag)) return;
  await env.PUSH.put(flag, "1", { expirationTtl: 86400 * 2 });
  if (slot !== "first" && wd === 0) return; // shops publish Mon-Sat
  if (TRIAL) return trialFetch(env);
  const log = [];
  for (const c of SHOP_CITIES) {
    try { const v = await fetchCity(env, c); v.slot = slot; await env.PUSH.put("shop:" + c.toLowerCase(), JSON.stringify(v)); log.push(c + " ok"); } catch (e) { log.push(c + " " + e.message); }
  }
  await env.PUSH.put("shop:log", JSON.stringify({ at: new Date().toISOString(), slot, log }), { expirationTtl: 86400 * 7 });
}

export async function shopRateApi(env, city) {
  const c = SHOP_CITIES.find(x => x.toLowerCase() === String(city || "").toLowerCase());
  if (!c) return [{ none: true, trial: TRIAL && env.PUSH ? JSON.parse(await env.PUSH.get("shop:trial") || "null") : null, cities: SHOP_CITIES, key: !!env.SHOPRATE_KEY, log: env.PUSH ? JSON.parse(await env.PUSH.get("shop:log") || "null") : null }];
  if (TRIAL) return [{ none: true, city: c }];
  const v = env.PUSH && await env.PUSH.get("shop:" + c.toLowerCase());
  return [v ? JSON.parse(v) : { none: true, city: c }];
}
