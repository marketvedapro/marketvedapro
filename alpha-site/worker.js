// The private Alpha site: the app from the "alpha" branch, on its own address.
// It only reads: market files come from marketvedapro.com and prices from the live data service.
// Phone notifications, feedback, visit counts and the admin page are never passed on.
const MAIN = "https://marketvedapro.com";
const READ = new Set(__PATHS__);
const own = (req, url) => {
  const o = req.headers.get("Origin"), s = req.headers.get("Sec-Fetch-Site");
  return o ? o === url.origin : s === "same-origin";
};
const mark = r => { const h = new Headers(r.headers); h.set("X-Robots-Tag", "noindex, nofollow"); return new Response(r.body, { status: r.status, statusText: r.statusText, headers: h }); };
// Daily buying and selling by foreign investors (NSDL FPI Monitor) and mutual funds (SEBI), this month. Kept for 3 hours.
const num = s => { const v = parseFloat(s.replace(/[,()\s]/g, "")); return s.includes("(") ? -v : v; };
const rows = h => (h.match(/<tr[\s\S]*?<\/tr>/gi) || []).map(r => (r.match(/<t[dh][^>]*>[\s\S]*?<\/t[dh]>/gi) || []).map(c => c.replace(/<[^>]*>/g, " ").replace(/&nbsp;/gi, " ").replace(/&amp;/gi, "&").replace(/\s+/g, " ").trim()));
const MON = "JanFebMarAprMayJunJulAugSepOctNovDec";
const day = s => { const m = /^(\d{1,2})[ -]([A-Z][a-z]{2}),?[ -](\d{4})$/.exec(s || ""); return m ? `${m[3]}-${String(MON.indexOf(m[2]) / 3 + 1).padStart(2, "0")}-${m[1].padStart(2, "0")}` : null; };
export function parseFpi(h) { const o = []; for (const c of rows(h)) { const d = day(c[0]); if (d && c[1] === "Equity" && /^Stock Exchange/i.test(c[2])) { const v = c.slice(3, 6).map(num); if (v.every(Number.isFinite)) o.push([d, ...v]); } } return o; }
export function parseMf(h) { const o = [], seen = new Set(); for (const c of rows(h)) { const d = day(c[0]); if (d && /^Equity$/i.test(c[1]) && !seen.has(d)) { const v = c.slice(2, 5).map(num); if (v.every(Number.isFinite)) { seen.add(d); o.push([d, ...v]); } } } return o; }
async function flows(ctx) {
  const key = new Request("https://alpha.cache/flows-v1"), hit = await caches.default.match(key); if (hit) return hit;
  const get = (u, f) => fetch(u, { headers: { "User-Agent": "Mozilla/5.0 (compatible; MarketVedaPro; +https://marketvedapro.com)" }, signal: AbortSignal.timeout(20000) }).then(r => r.ok ? r.text() : "").then(f).catch(() => []);
  const [fpi, mf] = await Promise.all([get("https://www.fpi.nsdl.co.in/web/Reports/Monthly.aspx", parseFpi), get("https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doMfd=yes&type=2", parseMf)]);
  const r = Response.json({ t: new Date().toISOString(), fpi, mf }, { headers: { "Cache-Control": `public, max-age=${fpi.length && mf.length ? 10800 : 120}` } });
  ctx.waitUntil(caches.default.put(key, r.clone())); return r;
}
// Fund search and NAV history from mfapi.in (AMFI data), kept here for hours so the free service is asked rarely.
async function funds(q, url, ctx) {
  const code = /^\/mf\/(\d{1,7})$/.exec(q), term = q === "/mf/search" ? (url.searchParams.get("q") || "").trim().toLowerCase().slice(0, 60) : "";
  if (!code && term.length < 3) return Response.json({ error: "bad request" }, { status: 400 });
  const path = code ? "/mf/" + code[1] : "/mf/search?q=" + encodeURIComponent(term), key = new Request("https://alpha.cache" + path), hit = await caches.default.match(key); if (hit) return hit;
  const r = await fetch("https://api.mfapi.in" + path, { headers: { Accept: "application/json" }, signal: AbortSignal.timeout(20000) }).catch(() => null);
  if (!r || !r.ok) return Response.json({ error: "source " + (r ? r.status : "timeout") }, { status: 502 });
  const o = new Response(r.body, { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=14400" } });
  ctx.waitUntil(caches.default.put(key, o.clone())); return o;
}
export default {
  async fetch(req, env, ctx) {
    const url = new URL(req.url), p = url.pathname;
    if (p === "/robots.txt") return new Response("User-agent: *\nDisallow: /\n", { headers: { "Content-Type": "text/plain" } });
    if (p.startsWith("/svc/")) {
      const q = p.slice(4);
      if (q === "/flows" && req.method === "GET") return own(req, url) ? mark(await flows(ctx)) : Response.json({ error: "Forbidden" }, { status: 403 });
      if (q.startsWith("/mf/") && req.method === "GET") return own(req, url) ? mark(await funds(q, url, ctx)) : Response.json({ error: "Forbidden" }, { status: 403 });
      if (!READ.has(q)) return Response.json({ error: "Not in the Alpha version" }, { status: 404 });
      if (!own(req, url)) return Response.json({ error: "Forbidden" }, { status: 403 });
      const h = new Headers(req.headers); h.set("Origin", MAIN); h.delete("Cookie"); h.delete("X-Admin-Key"); h.delete("Authorization"); h.delete("Referer");
      return mark(await env.SVC.fetch(new Request("https://svc" + q + url.search, { method: req.method, headers: h, body: req.method === "GET" || req.method === "HEAD" ? undefined : req.body, duplex: "half" })));
    }
    if (p.startsWith("/data/")) {
      if (req.method !== "GET" && req.method !== "HEAD") return new Response(null, { status: 405 });
      return mark(await fetch(MAIN + p, { cf: { cacheTtl: 60, cacheEverything: true } }));
    }
    return mark(await env.ASSETS.fetch(req));
  }
};
