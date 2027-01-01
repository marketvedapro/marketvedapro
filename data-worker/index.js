// MarketVedaPro data service (Cloudflare Worker): price history and company details for any NSE/BSE stock.
// Also runs phone notifications (push.js): stores push subscriptions (no personal data) and sends market, gold/silver and IPO alerts.
// Chart and company data are read-only, no personal data. Answers are cached at the edge so Yahoo Finance is asked rarely.
//   GET /chart?s=RELIANCE.NS&r=1d|5d|1mo|6mo|1y|5y|max   -> {s, r, t:[unix], c:[close], prev, cur}
//   GET /info?s=RELIANCE.NS                               -> key figures and company profile

import { pushApi, pushCron, dataKick } from "./push.js";
import { liveApi, tickApi, ticksApi, ipoLiveApi, ocApi, ocpApi, activeApi, goldSrcApi, nseDayChart } from "./live.js";
import { companiesApi, checkApi } from "./allot.js";
import { adminApi } from "./admin.js";
import { greetPublic } from "./greet.js";
import { aiApi } from "./ai.js";
import { newsApi } from "./news.js";
import { sttApi } from "./stt.js";
import { ocrApi } from "./ocr.js";
import { shopRateApi } from "./shoprate.js";
import { nseFilings } from "./live.js";
import { stockNews } from "./news.js";

const ALLOWED = ["https://marketvedapro.com", "https://www.marketvedapro.com", "https://vanapalliveerasankar427.github.io"];
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36";
const RANGES = { "1dm": ["1d", "1m", 20], "5dm": ["5d", "5m", 120], "3mo": ["3mo", "1d", 1800], "2y": ["2y", "1wk", 21600], "1d": ["1d", "5m", 60], "5d": ["5d", "15m", 300], "1mo": ["1mo", "1d", 1800], "6mo": ["6mo", "1d", 3600], "1y": ["1y", "1d", 3600], "5y": ["5y", "1wk", 21600], "max": ["max", "1mo", 43200] };
const SYM = /^[A-Za-z0-9^._&=-]{1,30}$/;

function cors(req) {
  const o = req.headers.get("Origin") || "";
  return { "Access-Control-Allow-Origin": ALLOWED.includes(o) ? o : ALLOWED[0], "Access-Control-Allow-Methods": "GET,POST,OPTIONS", "Access-Control-Allow-Headers": "Content-Type, X-Admin-Key, Authorization", "Vary": "Origin" };
}
const out = (req, body, status = 200, maxAge = 0) => new Response(JSON.stringify(body), {
  status, headers: { "Content-Type": "application/json", "Cache-Control": maxAge ? `public, max-age=${maxAge}` : "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", ...cors(req) } });

// ---- Shield: keeps bots, scrapers and attackers off the service --------------------------------------
// 1) Only our own site (and its installed app) may use the API from a browser; scripts with no Origin may only
//    read the public registrar list (the data job uses it) and the health check.
// 2) Per-address limits: Cloudflare's rate limiter when bound, plus a per-instance counter as a backstop.
// 3) Known attack tools and junk requests are turned away before any work is done.
const BAD_UA = /sqlmap|nikto|nmap|masscan|zgrab|nuclei|acunetix|wpscan|dirbuster|gobuster|ffuf|feroxbuster|havij|netsparker|jaeles|httpx|whatweb|python-requests\/2\.[0-9]+$|libwww-perl|go-http-client\/1\.1$|scrapy|semrush|ahrefs|mj12bot|dotbot|petalbot|bytespider/i;
const OPEN_PATHS = new Set(["/", "/companies"]);
const LIMITS = { strict: [20, 60], ai: [12, 60], auth: [20, 60], normal: [240, 60] }; // [requests, seconds] per address
const TIER = p => p === "/check" || p === "/fb" || p === "/v" || p.startsWith("/push/") ? "strict" : p === "/ai" || p === "/stt" || p === "/ocr" ? "ai" : p.startsWith("/admin/") ? "auth" : "normal";
const HITS = new Map();
function localLimit(key, [n, sec]) {
  const now = Date.now(), w = HITS.get(key);
  if (!w || now - w.t > sec * 1000) { HITS.set(key, { t: now, c: 1 }); if (HITS.size > 5000) HITS.clear(); return true; }
  return ++w.c <= n;
}
const deny = (req, status, msg) => new Response(JSON.stringify({ error: msg }), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store", "Retry-After": status === 429 ? "60" : "", ...cors(req) } });
async function shield(req, env, url) {
  const p = url.pathname, ua = req.headers.get("User-Agent") || "", o = req.headers.get("Origin") || "";
  if (!ua || BAD_UA.test(ua)) return deny(req, 403, "blocked");
  if (url.search.length > 600 || /(\.\.|%2e%2e|<script|union\s+select|\/etc\/passwd|\bwp-(admin|login)|\.php\b|\.env\b|\.git\/)/i.test(decodeURIComponent(p + url.search).slice(0, 800))) return deny(req, 400, "bad request");
  if (req.method !== "GET" && req.method !== "POST") return deny(req, 405, "method not allowed");
  if (req.method === "POST" && +(req.headers.get("Content-Length") || 0) > 64 * 1024 && p !== "/stt" && p !== "/ocr") return deny(req, 413, "too large");
  if (!OPEN_PATHS.has(p) && !ALLOWED.includes(o)) return deny(req, 403, "use marketvedapro.com");
  const ip = req.headers.get("CF-Connecting-IP") || "0", tier = TIER(p), key = tier + "|" + ip;
  if (!localLimit(key, LIMITS[tier])) return deny(req, 429, "too many requests, slow down");
  const rl = tier === "normal" ? env.RL : env.RL_STRICT;
  if (rl) { try { const { success } = await rl.limit({ key }); if (!success) return deny(req, 429, "too many requests, slow down"); } catch {} }
  return null;
}

let YC = null; // Yahoo cookie + crumb, needed for company details
async function crumb() {
  if (YC && Date.now() - YC.at < 3600e3) return YC;
  const r = await fetch("https://fc.yahoo.com/", { headers: { "User-Agent": UA }, redirect: "manual" });
  const ck = (r.headers.getSetCookie ? r.headers.getSetCookie() : [r.headers.get("set-cookie") || ""]).map(s => s.split(";")[0]).filter(Boolean).join("; ");
  const c = await (await fetch("https://query2.finance.yahoo.com/v1/test/getcrumb", { headers: { "User-Agent": UA, Cookie: ck } })).text();
  if (!c || c.length > 40 || /</.test(c)) throw new Error("no crumb");
  return (YC = { c, ck, at: Date.now() });
}

async function chart(s, r, ohlc) {
  const [range, interval] = RANGES[r];
  const j = await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(s)}?range=${range}&interval=${interval}&includePrePost=false`, { headers: { "User-Agent": UA } })).json();
  const res = j && j.chart && j.chart.result && j.chart.result[0];
  if (!res) return null;
  const q = (res.indicators && res.indicators.quote && res.indicators.quote[0]) || {};
  const t = [], c = [], o = [], h = [], l = [], v = [], r2 = x => Math.round(x * 100) / 100;
  (res.timestamp || []).forEach((ts, i) => {
    const cl = q.close && q.close[i]; if (cl == null) return;
    t.push(ts); c.push(r2(cl));
    if (ohlc) { o.push(r2(q.open?.[i] ?? cl)); h.push(r2(q.high?.[i] ?? cl)); l.push(r2(q.low?.[i] ?? cl)); v.push(q.volume?.[i] || 0); }
  });
  const m = res.meta || {};
  return { s, r, t, c, ...(ohlc ? { o, h, l, v } : {}), cur: m.regularMarketPrice, prev: r === "1d" ? (m.chartPreviousClose || m.previousClose) : c[0], hi52: m.fiftyTwoWeekHigh, lo52: m.fiftyTwoWeekLow, ccy: m.currency };
}

const raw = v => (v && typeof v === "object" && "raw" in v) ? v.raw : (typeof v === "number" ? v : null);
// Company details: the app's own daily files first (history job), Yahoo only for shares without one
async function info(sym) {
  const base = String(sym || "").replace(/\.(NS|BO)$/, "");
  if (/^[A-Z0-9&\-]{1,20}$/.test(base)) {
    const f = await fetch("https://raw.githubusercontent.com/marketvedapro/marketvedapro/hist/f/" + encodeURIComponent(base) + ".json", { cf: { cacheTtl: 3600 } }).then(r => r.ok ? r.json() : null).catch(() => null);
    if (f && (f.sector || f.pe != null || f.hi52 != null)) return { s: base, ...f };
  }
  return yahooInfo(/[.^]/.test(sym) ? sym : base + ".NS");
}
async function yahooInfo(s) {
  const y = await crumb();
  const mods = "price,summaryDetail,defaultKeyStatistics,financialData,assetProfile";
  const j = await (await fetch(`https://query1.finance.yahoo.com/v10/finance/quoteSummary/${encodeURIComponent(s)}?modules=${mods}&crumb=${encodeURIComponent(y.c)}`, { headers: { "User-Agent": UA, Cookie: y.ck } })).json();
  const R = j && j.quoteSummary && j.quoteSummary.result && j.quoteSummary.result[0];
  if (!R) { YC = null; return null; }
  const p = R.price || {}, d = R.summaryDetail || {}, k = R.defaultKeyStatistics || {}, f = R.financialData || {}, a = R.assetProfile || {};
  return {
    s, name: p.longName || p.shortName, ex: p.exchangeName,
    price: raw(p.regularMarketPrice), pct: raw(p.regularMarketChangePercent) != null ? raw(p.regularMarketChangePercent) * 100 : null,
    prev: raw(d.previousClose), open: raw(d.open), high: raw(d.dayHigh), low: raw(d.dayLow), vol: raw(d.volume), avgVol: raw(d.averageVolume),
    hi52: raw(d.fiftyTwoWeekHigh), lo52: raw(d.fiftyTwoWeekLow), mcap: raw(p.marketCap) || raw(d.marketCap),
    pe: raw(d.trailingPE), fpe: raw(d.forwardPE), pb: raw(k.priceToBook), eps: raw(k.trailingEps), bv: raw(k.bookValue),
    dy: raw(d.dividendYield) != null ? raw(d.dividendYield) * 100 : null, beta: raw(d.beta) ?? raw(k.beta),
    roe: raw(f.returnOnEquity) != null ? raw(f.returnOnEquity) * 100 : null, de: raw(f.debtToEquity),
    rev: raw(f.totalRevenue), profitM: raw(f.profitMargins) != null ? raw(f.profitMargins) * 100 : null,
    revG: raw(f.revenueGrowth) != null ? raw(f.revenueGrowth) * 100 : null, earnG: raw(f.earningsGrowth) != null ? raw(f.earningsGrowth) * 100 : null,
    sector: a.sector, industry: a.industry, about: a.longBusinessSummary, web: a.website, staff: a.fullTimeEmployees, city: a.city,
  };
}

export default {
  async fetch(req, env, ctx) {
    if (req.method === "OPTIONS") return new Response(null, { headers: cors(req) });
    const url = new URL(req.url), s = (url.searchParams.get("s") || "").trim();
    const blocked = await shield(req, env, url); if (blocked) return blocked;
    try {
      if (url.pathname === "/") return out(req, { ok: true, service: "MarketVedaPro data" }, 200, 300);
      if (url.pathname === "/live") { const [b, st] = await liveApi(ctx); return out(req, b, st || 200, b.open ? 30 : 300); }
      if (url.pathname === "/companies") { const [b, st] = await companiesApi(ctx, url.searchParams.get("reg")); return out(req, b, st || 200); }
      if (url.pathname === "/check" && req.method === "POST") { const [b, st] = await checkApi(req); return out(req, b, st || 200); }
      if (url.pathname === "/ipolive") { const [b, st] = await ipoLiveApi(ctx); return out(req, b, st || 200); }
      if (url.pathname === "/oc") { const [b, st] = await ocApi(ctx, s, url.searchParams.get("e"), +url.searchParams.get("n") || 0); return out(req, b, st || 200, b.open ? 20 : 300); }
      if (url.pathname === "/ocp") { const [b, st] = await ocpApi(ctx, url.searchParams); return out(req, b, st || 200, st ? 0 : b.open && b.r === "1d" ? 20 : 300); }
      if (url.pathname === "/why") { const sy = (url.searchParams.get("s") || "").toUpperCase().slice(0, 20), nm = (url.searchParams.get("n") || sy).slice(0, 60); const r = {};
        try { r.filings = await nseFilings(sy); } catch (e) { r.filingsErr = String(e.message || e); }
        try { r.news = await stockNews(nm, sy); } catch (e) { r.newsErr = String(e.message || e); }
        return out(req, r, 200, 300); }
      if (url.pathname === "/allotout") return out(req, JSON.parse((env.PUSH && await env.PUSH.get("allotout")) || '{"ids":[]}'), 200, 60);
      if (url.pathname === "/greet") { const [b, st] = await greetPublic(env); return out(req, b, st || 200, 60); }
      if (url.pathname === "/shoprate") { const [b, st] = await shopRateApi(env, url.searchParams.get("city")); return out(req, b, st || 200, 600); }
      if (url.pathname === "/goldsrc") { const [b, st] = await goldSrcApi(); return out(req, b, st || 200); }
      if (url.pathname === "/active") { const [b, st] = await activeApi(); return out(req, b, st || 200); }
      if (url.pathname === "/ticks") { const [b, st] = await ticksApi(url.searchParams.get("s")); return out(req, b, st || 200); }
      if (url.pathname === "/tick") { const [b, st] = await tickApi(ctx, s); return out(req, b, st || 200); }
      if (url.pathname === "/v" || url.pathname === "/fb" || url.pathname.startsWith("/admin/")) { const [b, st] = await adminApi(req, env, url.pathname); return out(req, b, st || 200); }
      if (url.pathname === "/news") { const [b, st] = await newsApi(ctx); return out(req, b, st || 200, 120); }
      if (url.pathname === "/ocr") { const [b, st] = await ocrApi(req, env, url); return out(req, b, st || 200); }
      if (url.pathname === "/stt") { const [b, st] = await sttApi(req, env, url); return out(req, b, st || 200); }
      if (url.pathname === "/ai") { const [b, st] = await aiApi(req, env, info); if (b instanceof Response) { const h = new Headers(b.headers); Object.entries(cors(req)).forEach(([k, v]) => h.set(k, v)); h.set("Access-Control-Expose-Headers", "X-Left"); return new Response(b.body, { status: 200, headers: h }); } return out(req, b, st || 200); }
      if (url.pathname.startsWith("/push/")) { const [b, st] = await pushApi(req, env, url.pathname); return out(req, b, st || 200); }
      if (!SYM.test(s)) return out(req, { error: "bad symbol" }, 400);
      const ohlc = url.searchParams.get("ohlc") === "1";
      const key = new Request(`https://mvp.cache${url.pathname}?s=${s}&r=${url.searchParams.get("r") || ""}&o=${ohlc ? 1 : 0}`);
      const cache = caches.default, hit = await cache.match(key);
      if (hit) { const r = new Response(hit.body, hit); Object.entries(cors(req)).forEach(([k, v]) => r.headers.set(k, v)); return r; }
      let body, age;
      if (url.pathname === "/chart") {
        const r = url.searchParams.get("r") || "1d";
        if (!RANGES[r]) return out(req, { error: "bad range" }, 400);
        // 1-day charts come from NSE itself (also works for SME shares); longer ranges from the history feed
        const NIDX = { "^NSEI": "NIFTY 50", "^NSEBANK": "NIFTY BANK", "^CNXIT": "NIFTY IT", "^INDIAVIX": "INDIA VIX" };
        if (r === "1d" && !ohlc && (/\.NS$/.test(s) || NIDX[s])) body = await nseDayChart(NIDX[s] || s.replace(/\.NS$/, ""), !!NIDX[s]).catch(() => null);
        if (!body) body = await chart(s, r, ohlc).catch(() => null);
        age = RANGES[r][2];
      } else if (url.pathname === "/info") {
        body = await info(s); age = 900;
      } else return out(req, { error: "not found" }, 404);
      if (!body || (body.c && body.c.length < 2 && url.pathname === "/chart")) return out(req, { error: "no data" }, 404);
      const res = out(req, body, 200, age);
      ctx.waitUntil(cache.put(key, res.clone()));
      return res;
    } catch (e) {
      return out(req, { error: String(e.message || e).slice(0, 120) }, 502);
    }
  },
  async scheduled(ev, env, ctx) {
    ctx.waitUntil(Promise.all([dataKick(env).catch(() => 0), pushCron(env)]));
  },
};
