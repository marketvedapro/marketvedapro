// Live prices for the site, straight from the exchanges, so the site does not depend on
// GitHub's schedule for prices. One answer is shared by every visitor through Cloudflare's cache:
// at most one fetch to NSE a minute during market hours, whoever is looking.
//
//   GET /live -> { t, src, idx: { NIFTY: {c, p}, ... }, q: { SYMBOL: [last, %change, mcap ₹cr], ... } }

const NSE = "https://www.nseindia.com";
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";
const SECN = { "NIFTY IT": "IT", "NIFTY BANK": "Bank", "NIFTY PHARMA": "Pharma", "NIFTY FMCG": "FMCG", "NIFTY AUTO": "Auto", "NIFTY METAL": "Metal", "NIFTY ENERGY": "Energy", "NIFTY REALTY": "Realty" };
const IDXN = { "NIFTY 50": "NIFTY", "NIFTY BANK": "BANKNIFTY", "NIFTY MIDCAP 100": "MIDCAP", "NIFTY SMALLCAP 100": "SMALLCAP", "INDIA VIX": "VIX", "NIFTY IT": "NIFTYIT" };
const YIDX = { NIFTY: "^NSEI", SENSEX: "^BSESN", BANKNIFTY: "^NSEBANK", MIDCAP: "NIFTY_MIDCAP_100.NS", SMALLCAP: "^CNXSC", VIX: "^INDIAVIX", NIFTYIT: "^CNXIT" };
import { shutDay } from "./holidays.js";
const SERIES = new Set(["EQ", "BE", "BZ", "SM", "ST", "IV", "RR"]);

const IST = () => new Date(Date.now() + 330 * 60000);
function marketOpen() {
  const n = IST(), m = n.getUTCHours() * 60 + n.getUTCMinutes();
  return !shutDay(n) && m >= 9 * 60 && m <= 15 * 60 + 40;
}
const num = v => { const n = parseFloat(String(v ?? "").replace(/,/g, "")); return Number.isFinite(n) ? n : null; };

let SESS = null;  // NSE cookie, reused for a few minutes in this worker instance
async function nseCookie() {
  if (SESS && Date.now() - SESS.at < 240e3) return SESS.c;
  return (SESS = { c: await nseSession(), at: Date.now() }).c;
}
async function nseSession() {
  const r = await fetch(NSE + "/", { headers: { "User-Agent": UA, Accept: "text/html", "Accept-Language": "en-IN,en;q=0.9" } });
  const set = r.headers.getSetCookie ? r.headers.getSetCookie() : (r.headers.get("set-cookie") || "").split(/,(?=\s*\w+=)/);
  return set.map(c => c.split(";")[0].trim()).filter(Boolean).join("; ");
}
async function nseJson(path, ref, cookie) {
  const r = await fetch(NSE + path, { headers: { "User-Agent": UA, Accept: "application/json, text/plain, */*", "Accept-Language": "en-IN,en;q=0.9", Referer: NSE + ref, Cookie: cookie } });
  if (!r.ok) throw new Error("NSE " + r.status);
  return r.json();
}


/* Bonus / split / consolidation going ex today: NSE's live list still compares with the old, unadjusted close,
   so a 1:1 bonus shows as a -50% fall. Adjust with the ratio from the corporate actions file. */
let CAF = { day: "", f: {} };
function caRatio(t) {
  t = String(t || ""); let f = 1, m;
  if ((m = t.match(/bonus\D*?(\d+)\s*:\s*(\d+)/i)) && +m[2] > 0) f *= (+m[1] + +m[2]) / +m[2];
  if ((m = t.match(/from\s*r[se]\.?\s*([\d.]+)[^\d]*?to\s*r[se]\.?\s*([\d.]+)/i)) && +m[1] > 0 && +m[2] > 0) f *= +m[1] / +m[2];
  return f;
}
async function caFactors() {
  const day = new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10);
  if (CAF.day === day) return CAF.f;
  const f = {};
  try {
    const j = await (await fetch("https://marketvedapro.com/data/events.json", { cf: { cacheTtl: 1800 } })).json();
    // weekend/holiday: prices are still the last session's, so ex-dates from that session on still apply
    const days = new Set([day]); const d = new Date(Date.parse(day + "T00:00:00Z"));
    for (let i = 0; i < 6 && shutDay(d); i++) { d.setUTCDate(d.getUTCDate() - 1); days.add(d.toISOString().slice(0, 10)); }
    for (const e of j.e || []) if (e[0] === "a" && days.has(e[1])) { const r = caRatio(e[3]); if (r !== 1) f[e[2]] = (f[e[2]] || 1) * r; }
  } catch { return {}; }
  CAF = { day, f }; return f;
}
// adjusted % change; only when the raw move matches the ratio (in case the feed is already adjusted)
function caAdj(sym, p, F, c, pc) {
  const f = F && F[sym]; if (!f || p == null) return p;
  // with the price and NSE's unadjusted previous close, work it out exactly (a rounded % loses precision: 19.40 vs 19.56)
  const a = c && pc ? c * f / pc : (1 + p / 100) * f;
  return a > 0.6 && a < 1.6 ? +((a - 1) * 100).toFixed(2) : p;
}

async function fromNse() {
  const cookie = await nseSession();
  const [st, ai] = await Promise.all([
    nseJson("/api/live-analysis-stocksTraded", "/market-data/stocks-traded", cookie),
    nseJson("/api/allIndices", "/market-data/live-market-indices", cookie).catch(() => null),
  ]);
  const rows = st?.total?.data || [];
  const q = {}, CA = await caFactors(), div = mcDiv(rows);
  for (const r of rows) {
    if (!SERIES.has(r.series) || /-RE\d*$/.test(r.symbol)) continue; // rights entitlements are not shares
    const c = num(r.lastPrice), p = caAdj(r.symbol, num(r.pchange), CA, c, num(r.previousClose));
    if (c == null || p == null) continue;
    const mc = mcCr(r.totalMarketCap, div);
    q[r.symbol] = mc ? [c, +p.toFixed(2), Math.round(mc)] : [c, +p.toFixed(2)];
  }
  const idx = {};
  for (const r of ai?.data || []) {
    const k = IDXN[r.index];
    if (k && num(r.last) != null) idx[k] = { c: num(r.last), p: +num(r.percentChange).toFixed(2) };
  }
  if (Object.keys(q).length < 500) throw new Error("NSE gave " + Object.keys(q).length + " stocks");
  return { q, idx };
}


// close of the session before the latest one (Yahoo's chartPreviousClose can point a day too far back)
async function yPrev(sym, m, UA0) {
  // Yahoo's own day change is the most reliable: its daily bars sometimes miss a session, and then
  // chartPreviousClose points at the session before (Sensex showed -1.00% instead of -0.02% on 23 Dec)
  const fc = m.fulldayChange ?? m.regularMarketChange;
  if (m.regularMarketPrice && fc != null && isFinite(fc)) return m.regularMarketPrice - fc;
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
async function yahooIdx(keys) {
  const out = {};
  await Promise.all(keys.map(async k => {
    try {
      const j = await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(YIDX[k])}?range=1d&interval=5m`, { headers: { "User-Agent": UA } })).json();
      const m = j.chart.result[0].meta, c = m.regularMarketPrice, pv = await yPrev(YIDX[k], m, UA);
      if (c && pv) out[k] = { c: +c.toFixed(2), p: +((c / pv - 1) * 100).toFixed(2), ch: +(c - pv).toFixed(2) };
    } catch {}
  }));
  return out;
}

const DP = "https://statewisebcast.dpgold.in:7768/VOTSBroadcastStreaming/Services/xml/GetLiveRateByTemplateID/dpgold";
async function gold() {  // same source and rules as the GitHub job: 24K per 10 g, silver per kg
  const t = await (await fetch(DP, { headers: { "User-Agent": UA } })).text();
  const g = {};
  for (const line of t.split(/\r?\n/)) {
    const p = line.split("\t").map(x => x.trim());
    if (p.length < 5) continue;
    const name = p[2].toUpperCase(), val = num(p[4]) || num(p[3]);
    if (!val) continue;
    if (name.includes("GOLD") && name.includes("999") && !g.g24) g.g24 = Math.round(val < 50000 ? val * 10 : val);
    if (name.includes("GOLD") && /916|22 ?K/.test(name) && !g.g22) g.g22 = Math.round(val < 50000 ? val * 10 : val);
    if (name.includes("SILVER") && name.includes("1 KG") && !g.s) g.s = Math.round(val);
  }
  if (g.g24 && !g.g22) g.g22 = Math.round(g.g24 * 916 / 999);  // 22K = 91.6% pure, the standard hallmark ratio
  return g.g24 ? { ...g, src: "dP Gold" } : null;
}

// NSE has sent market cap in ₹ lakh and in ₹ crore on different days: tell which from the biggest company
// (India's largest is worth a few lakh crore up to some tens of lakh crore) and return what to divide by to get ₹ crore.
export function mcDiv(rows) {
  let m = 0; for (const r of rows || []) { const v = num(r.totalMarketCap); if (v > m) m = v; }
  return m > 1e12 ? 1e7 : m > 2e7 ? 100 : 1;
}
// ₹ crore, from "29,215.34 Cr", "85.2 Lakh" or a plain number in the unit found by mcDiv
export function mcCr(v, div) {
  const n = num(v), u = String(v ?? "").toLowerCase(); if (!n) return null;
  return /cr/.test(u) ? (/lakh|lac|\bl\b/.test(u) ? n * 1e5 : n) : /lakh|lac/.test(u) ? n / 100 : n / div;
}
async function build() {
  let q = null, idx = {}, src = [];
  try { ({ q, idx } = await fromNse()); src.push("NSE"); } catch (e) { src.push("NSE failed: " + String(e.message || e).slice(0, 60)); }
  const missing = Object.keys(YIDX).filter(k => !idx[k]);  // SENSEX is never on NSE
  if (missing.length) { Object.assign(idx, await yahooIdx(missing)); src.push("Yahoo indices"); }
  const g = await gold().catch(e => (src.push("gold failed: " + String(e.message || e).slice(0, 40)), null));
  return { t: new Date().toISOString(), src: src.join(", "), open: marketOpen(), idx, q: q || {}, gold: g };
}

export { build as liveSnapshot };

export async function liveApi(ctx) {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/live-v1");
  const hit = await cache.match(key);
  if (hit) return [await hit.json()];
  const body = await build();
  const ttl = body.open ? 55 : 600;  // a minute in market hours, ten otherwise
  if (Object.keys(body.q).length || Object.keys(body.idx).length)
    ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${ttl}` } })));
  return [body];
}

// GET /tick?s=RELIANCE -> one stock's last price from NSE, at most 2 seconds old
// GET /tick?s=INDICES  -> the index strip
let TR = null, TRP = null;
const YT = {}, YQ = {}; // newest Yahoo quote time and value per index, per worker instance
async function tradedRow(sym, cookie) {
  if (!TR || Date.now() - TR.at > 1500) {
    if (!TRP) TRP = nseJson("/api/live-analysis-stocksTraded", "/market-data/stocks-traded", cookie)
      .then(st => { const m = new Map(); for (const r of st?.total?.data || []) if (SERIES.has(r.series)) m.set(r.symbol, r); if (m.size > 500) TR = { at: Date.now(), m }; })
      .catch(() => {}).finally(() => { TRP = null; });
    await TRP;
  }
  return TR?.m.get(sym) || null;
}
async function yahooTick(sym) {
  const r = await fetch("https://query1.finance.yahoo.com/v8/finance/chart/" + encodeURIComponent(sym) + ".NS?range=1d&interval=1m", { headers: { "User-Agent": "Mozilla/5.0" } });
  const m = r.ok ? (await r.json())?.chart?.result?.[0]?.meta : null;
  if (!m || m.regularMarketPrice == null) throw new Error("no quote");
  const c = m.regularMarketPrice, pc = m.chartPreviousClose ?? m.previousClose;
  return { s: sym, t: new Date().toISOString(), at: null, open: marketOpen(), c, ch: pc ? +(c - pc).toFixed(2) : null, p: pc ? +((c / pc - 1) * 100).toFixed(2) : null, pc, src: "yahoo" };
}
export async function tickApi(ctx, s) {
  const sym = String(s || "").toUpperCase().replace(/\.NS$/, "");
  if (!/^[A-Z0-9&\-]{1,20}$/.test(sym)) return [{ error: "bad symbol" }, 400];
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/tick-" + encodeURIComponent(sym));
  const hit = await cache.match(key);
  if (hit) return [await hit.json()];
  let body;
  const go = async retry => {
    const cookie = retry ? (SESS = null, await nseCookie()) : await nseCookie();
    if (sym === "INDICES") {
      const ai = await nseJson("/api/allIndices", "/market-data/live-market-indices", cookie);
      const idx = {};
      const prev = {};
      const sec = {};
      for (const r of ai?.data || []) { const sk = SECN[r.index]; if (sk && num(r.percentChange) != null) sec[sk] = +num(r.percentChange).toFixed(2); const k = IDXN[r.index]; if (k) { idx[k] = { c: num(r.last), p: +num(r.percentChange).toFixed(2), ch: num(r.variation) }; prev[k] = num(r.previousClose); } }
      Object.assign(idx, await yahooIdx(["SENSEX"]));
      // NSE's newer index feed moves every few seconds (the old list once a minute)
      try {
        const gi = await nseJson("/api/NextApi/apiClient?functionName=getIndexData&&type=All", "/market-data/live-market-indices", cookie);
        for (const r of gi?.data || []) { const k = IDXN[r.indexName]; const c = num(r.last), pv = num(r.previousClose); const sk = SECN[r.indexName]; if (sk && c && pv) sec[sk] = +((c / pv - 1) * 100).toFixed(2); if (k && c && pv) idx[k] = { c, p: +((c / pv - 1) * 100).toFixed(2), ch: +(c - pv).toFixed(2) }; }
      } catch {}
      return { t: new Date().toISOString(), open: marketOpen(), idx, sec };
    }
    // NSE's own quote service: price, day range and the buy/sell order book (fresh each second)
    const nq = await nseQuote(sym, cookie).catch(() => null);
    if (nq) { const F = await caFactors(); let { pc } = nq; if (F[sym] && pc && !nq.pcFix) pc = +(pc / F[sym]).toFixed(2);
      return { ...nq, t: new Date().toISOString(), at: null, open: marketOpen(), pc, ch: pc ? +(nq.c - pc).toFixed(2) : nq.ch, p: pc ? +((nq.c / pc - 1) * 100).toFixed(2) : nq.p, src: "nse" }; }
    // fallback: the whole live list (one NSE call every 1.5 s at most, shared by everyone)
    const r = await tradedRow(sym, cookie);
    if (r) { const c = num(r.lastPrice); let pc = num(r.previousClose) ?? (c != null && num(r.change) != null ? c - num(r.change) : null);
      const F = await caFactors(), p0 = +num(r.pchange).toFixed(2), p = caAdj(sym, p0, F, c, pc);
      if (p !== p0 && pc) pc = +(pc / F[sym]).toFixed(2);
      const o = { s: sym, t: new Date().toISOString(), at: null, open: marketOpen(), c, ch: p !== p0 && pc ? +(c - pc).toFixed(2) : num(r.change) ?? (pc != null ? +(c - pc).toFixed(2) : null),
        p, pc, src: "nse" };
      return o; }
    const j = await nseJson("/api/quote-equity?symbol=" + encodeURIComponent(sym), "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null);
    const p = j?.priceInfo;
    if (!p || num(p.lastPrice) == null) return await yahooTick(sym);
    return { s: sym, t: new Date().toISOString(), at: j?.metadata?.lastUpdateTime || null, open: marketOpen(),
      c: num(p.lastPrice), ch: num(p.change), p: +num(p.pChange).toFixed(2), pc: num(p.previousClose), o: num(p.open),
      h: num(p.intraDayHighLow?.max), l: num(p.intraDayHighLow?.min) };
  };
  try { body = await go(false); } catch { try { body = await go(true); } catch (e) { return [{ error: String(e.message || e).slice(0, 80) }, 502]; } }
  ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${body.open ? 1 : 60}` } })));
  return [body];
}

/* Live IPO bidding from NSE: times subscribed for every issue open now (the site's IPO list is refreshed less often). */
export async function ipoLiveApi(ctx) {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/ipolive");
  const hit = await cache.match(key);
  if (hit) return [await hit.json()];
  const n = v => { const x = parseFloat(String(v ?? "").replace(/,/g, "")); return isFinite(x) ? x : null; };
  let body;
  try {
    const cookie = await nseCookie();
    const j = await nseJson("/api/ipo-current-issue", "/market-data/all-upcoming-issues-ipo", cookie);
    const rows = Array.isArray(j) ? j : (j?.data || []);
    body = { t: new Date().toISOString(), ipos: rows.map(r => ({ sym: r.symbol, n: r.companyName,
      sub: n(r.noOfTotalMeantcons) ?? n(r.noOfTime), bid: n(r.noOfSharesBid), off: n(r.noOfSharesOffered) })).filter(r => r.sym) };
  } catch (e) { return [{ error: String(e.message || e).slice(0, 80) }, 502]; }
  ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${marketOpen() ? 120 : 900}` } })));
  return [body];
}


// ---- option chain: calls and puts around the current price, for an index or an F&O stock ----
const OC_IDX = new Set(["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "NIFTYNXT50"]);
export async function ocApi(ctx, sym, exp, n) {
  const lastKey = new Request(`https://mvp.cache/oclast?s=${encodeURIComponent(String(sym || "NIFTY").toUpperCase())}&e=${encodeURIComponent(exp || "")}`);
  let err;
  for (let t = 0; t < 2; t++) {
    try {
      const [b, st] = await ocFetch(ctx, sym, exp, n, t === 1);
      if (!st) ctx.waitUntil(caches.default.put(lastKey, new Response(JSON.stringify(b), { headers: { "Cache-Control": "max-age=86400" } })));
      return [b, st];
    } catch (e) { err = e; SESS = null; }
  }
  // NSE refused us: use the copy our GitHub job saves (nearest expiry), then the last good copy
  try {
    const r = await fetch(`https://marketvedapro.com/data/oc/${encodeURIComponent(String(sym || "NIFTY").toUpperCase())}.json`, { cf: { cacheTtl: 60 } });
    if (r.ok) { const b = await r.json(); if (!exp || exp === b.e) { b.stale = 1; return [b]; } }
  } catch (e) {}
  const last = await caches.default.match(lastKey);
  if (last) { const b = await last.json(); b.stale = 1; return [b]; }
  return [{ error: String(err && err.message || err) }, 502];
}
async function ocFetch(ctx, sym, exp, n, alt) {
  // alt: NSE's second domain, which sometimes answers when the first refuses
  const H = alt ? "https://www.nseindia.in" : NSE;
  const jget = async (path, ref, cookie) => {
    const r = await fetch(H + path, { headers: { "User-Agent": UA, Accept: "application/json, text/plain, */*", "Accept-Language": "en-IN,en;q=0.9", Referer: H + ref, Cookie: cookie } });
    if (!r.ok) throw new Error("NSE " + r.status);
    return r.json();
  };
  const sess = async () => {
    if (!alt) return nseCookie();
    const r = await fetch(H + "/", { headers: { "User-Agent": UA, Accept: "text/html", "Accept-Language": "en-IN,en;q=0.9" } });
    const set = r.headers.getSetCookie ? r.headers.getSetCookie() : [];
    return set.map(c => c.split(";")[0].trim()).filter(Boolean).join("; ");
  };
  sym = String(sym || "NIFTY").toUpperCase().replace(/[^A-Z0-9&-]/g, "");
  const w = Math.max(5, Math.min(40, n || 15));
  const key = new Request(`https://mvp.cache/oc?s=${encodeURIComponent(sym)}&e=${encodeURIComponent(exp || "")}&n=${w}`);
  const hit = await caches.default.match(key);
  if (hit) return [await hit.json()];
  const cookie = await sess();
  const ref = "/option-chain";
  // expiry list changes rarely: keep it 30 min so a chain needs one NSE call, not two
  const ek = new Request(`https://mvp.cache/ocx?s=${encodeURIComponent(sym)}`);
  let exps = null; const eh = await caches.default.match(ek);
  if (eh) exps = await eh.json();
  if (!exps) {
    const info = await jget(`/api/option-chain-contract-info?symbol=${encodeURIComponent(sym)}`, ref, cookie);
    exps = (info && info.expiryDates) || [];
    if (exps.length) ctx.waitUntil(caches.default.put(ek, new Response(JSON.stringify(exps), { headers: { "Cache-Control": "max-age=1800" } })));
  }
  if (!exps.length) return [{ error: "no option contracts", s: sym }, 404];
  const e = exps.includes(exp) ? exp : exps[0];
  const type = OC_IDX.has(sym) ? "Indices" : "Equity";
  const j = await jget(`/api/option-chain-v3?type=${type}&symbol=${encodeURIComponent(sym)}&expiry=${encodeURIComponent(e)}`, ref, cookie);
  const data = (j && j.records && j.records.data) || [];
  let u = null;
  const leg = x => x ? { l: num(x.lastPrice), ch: num(x.change), p: num(x.pChange), oi: num(x.openInterest), coi: num(x.changeinOpenInterest), iv: num(x.impliedVolatility), v: num(x.totalTradedVolume), b: num(x.buyPrice1), a: num(x.sellPrice1) } : null;
  const rows = data.map(r => { u = u || num((r.CE || r.PE || {}).underlyingValue); return { k: num(r.strikePrice), c: leg(r.CE), p: leg(r.PE) }; }).filter(r => r.k != null).sort((a, b) => a.k - b.k);
  u = u || num(j && j.records && j.records.underlyingValue);
  let at = rows.findIndex(r => r.k >= u); if (at < 0) at = rows.length - 1;
  const near = rows.slice(Math.max(0, at - w), at + w);
  const tot = (side) => rows.reduce((s, r) => s + ((r[side] && r[side].oi) || 0), 0);
  // resistance: biggest call OI at or above the price; support: biggest put OI at or below it
  const top = side => rows.filter(r => side === "c" ? r.k >= u : r.k <= u).reduce((b, r) => ((r[side] && r[side].oi) || 0) > ((b && b[side] && b[side].oi) || 0) ? r : b, null);
  const sr = top("c"), sp = top("p");
  const body = { s: sym, type, u, e, exps: exps.slice(0, 8), rows: near, res: sr && sr.k, sup: sp && sp.k, pcr: tot("c") ? +(tot("p") / tot("c")).toFixed(2) : null, t: new Date().toISOString(), open: marketOpen() };
  ctx.waitUntil(caches.default.put(key, new Response(JSON.stringify(body), { headers: { "Cache-Control": `max-age=${body.open ? 20 : 600}` } })));
  return [body];
}


// GET /ocp?s=NIFTY&e=05-Jan-2027&k=25250&t=CE&r=1d|all -> one option contract's own prices: today's trades, or each day's close
export async function ocpApi(ctx, q) {
  const sym = String(q.get("s") || "").toUpperCase(), e = q.get("e") || "", k = +q.get("k"), t = q.get("t") === "PE" ? "PE" : "CE", day = q.get("r") !== "all";
  const m = /^(\d{2})-([A-Z][a-z]{2})-(20\d{2})$/.exec(e), mo = m ? ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"].indexOf(m[2]) + 1 : 0;
  if (!/^[A-Z0-9&\-]{1,20}$/.test(sym) || !mo || !(k > 0 && k < 1e7)) return [{ error: "bad contract" }, 400];
  const key = new Request(`https://mvp.cache/ocp?s=${encodeURIComponent(sym)}&e=${e}&k=${k}&t=${t}&r=${day ? 1 : 0}`), hit = await caches.default.match(key);
  if (hit) return [await hit.json()];
  const kind = OC_IDX.has(sym) ? "OPTIDX" : "OPTSTK", T = [], C = []; let prev = null, err;
  for (let go = 0; go < 2; go++) {
    try {
      const cookie = await nseCookie();
      if (day) {
        const id = `${kind}${sym}${m[1]}-${String(mo).padStart(2, "0")}-${m[3]}${t}${k.toFixed(2)}`;
        const j = await nseJson("/api/chart-databyindex?index=" + encodeURIComponent(id), "/option-chain", cookie);
        let last = 0; for (const r of (j && j.grapthData) || []) { const ts = Math.floor(r[0] / 1000) - 19800, v = num(r[1]); if (!v || ts <= last) continue; last = ts; T.push(ts); C.push(v); } // NSE stamps are IST shown as UTC
        prev = num(j && j.closePrice);
      } else {
        const d = x => [x.getUTCDate(), x.getUTCMonth() + 1].map(v => String(v).padStart(2, "0")).join("-") + "-" + x.getUTCFullYear(), n = IST();
        const j = await nseJson(`/api/historicalOR/foCPV?from=${d(new Date(n - 89 * 864e5))}&to=${d(n)}&instrumentType=${kind}&symbol=${encodeURIComponent(sym)}&year=${m[3]}&expiryDate=${e}&optionType=${t}&strikePrice=${k}`, "/report-detail/fo_eq_security", cookie);
        const rows = ((j && j.data) || []).map(r => [Date.parse(String(r.FH_TIMESTAMP || "").replace(/-/g, " ") + " 10:00 UTC") / 1000, num(r.FH_CLOSING_PRICE), num(r.FH_TOT_TRADED_QTY)]).filter(r => r[0] && r[1] > 0 && r[2] > 0).sort((a, b) => a[0] - b[0]);
        for (const r of rows) if (r[0] !== T[T.length - 1]) { T.push(r[0]); C.push(r[1]); }
      }
      err = null; break;
    } catch (x) { err = x; SESS = null; }
  }
  if (err) return [{ error: String(err.message || err) }, 502];
  const body = { s: sym, e, k, side: t, r: day ? "1d" : "all", prev, t: T, c: C, open: marketOpen() };
  ctx.waitUntil(caches.default.put(key, new Response(JSON.stringify(body), { headers: { "Cache-Control": `max-age=${day ? (body.open ? 25 : 600) : 1800}` } })));
  return [body];
}

// GET /ticks?s=A,B,C  -> live price and % change for up to 60 symbols at once (the lists on screen)
export async function ticksApi(s) {
  const syms = [...new Set(String(s || "").toUpperCase().split(",").map(x => x.trim()).filter(x => /^[A-Z0-9&\-]{1,20}$/.test(x)))].slice(0, 60);
  if (!syms.length) return [{ error: "no symbols" }, 400];
  if (!marketOpen()) return [{ t: new Date().toISOString(), open: false, q: {} }];
  const cookie = await nseCookie();
  try { await tradedRow(syms[0], cookie); } catch {}
  if (!TR) return [{ error: "no live data" }, 502];
  const F = await caFactors(), q = {};
  for (const sym of syms) {
    const r = TR.m.get(sym); if (!r) continue;
    const c = num(r.lastPrice); if (c == null) continue;
    let pc = num(r.previousClose); const p0 = +num(r.pchange).toFixed(2), p = caAdj(sym, p0, F, c, pc);
    if (p !== p0 && pc) pc = +(pc / F[sym]).toFixed(2);
    q[sym] = [c, p];
  }
  return [{ t: new Date(TR.at).toISOString(), open: true, q }];
}


// GET /active -> NSE's most traded stocks right now (by value and by volume) and volume spurts; cached 30 s
export async function activeApi() {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/active");
  const hit = await cache.match(key); if (hit) return [await hit.json()];
  const cookie = await nseCookie();
  const pick = r => ({ s: r.symbol, c: num(r.lastPrice ?? r.ltp), p: +num(r.pChange).toFixed(2), v: num(r.totalTradedVolumecsv ?? r.quantityTraded), val: num(r.totalTradedValuecsv) });
  const [val, vol, sp] = await Promise.all([
    nseJson("/api/live-analysis-most-active-securities?index=value", "/market-data/most-active-equities", cookie).catch(() => null),
    nseJson("/api/live-analysis-most-active-securities?index=volume", "/market-data/most-active-equities", cookie).catch(() => null),
    nseJson("/api/live-analysis-volume-gainers", "/market-data/volume-gainers-spurts", cookie).catch(() => null)]);
  const body = { t: new Date().toISOString(), open: marketOpen(),
    value: (val?.data || []).slice(0, 20).map(pick), volume: (vol?.data || []).slice(0, 20).map(pick),
    spurts: (sp?.data || []).slice(0, 20).map(r => ({ s: r.symbol, c: num(r.ltp), p: +num(r.pChange).toFixed(2), x: r.week1AvgVolume ? +(parseVol(r.volume) / r.week1AvgVolume).toFixed(1) : null })) };
  if (!body.value.length && !body.volume.length) return [{ error: "NSE didn't answer" }, 502];
  // buyers vs sellers waiting: pending buy and sell quantity in NSE's order book for the 24 most traded stocks
  const top = [...new Set([...body.value, ...body.volume].map(r => r.s))].slice(0, 24), bs = [];
  for (let i = 0; i < top.length; i += 6) await Promise.all(top.slice(i, i + 6).map(async s => { const q = await nseQuote(s, cookie, 20000).catch(() => null); if (q && q.depth && q.depth.tb + q.depth.ts > 0) bs.push({ s, c: q.c, p: q.p, tb: q.depth.tb, ts: q.depth.ts, b: Math.round(q.depth.tb / (q.depth.tb + q.depth.ts) * 100) }); }));
  body.buyers = bs.filter(r => r.b > 50).sort((a, b) => b.b - a.b).slice(0, 10);
  body.sellers = bs.filter(r => r.b < 50).sort((a, b) => a.b - b.b).slice(0, 10);
  await cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=" + (body.open ? 60 : 600) } }));
  return [body];
}
const parseVol = s => { const m = String(s || "").replace(/,/g, "").match(/([\d.]+)\s*(L|Cr)?/); return m ? +m[1] * (m[2] === "Cr" ? 1e7 : m[2] === "L" ? 1e5 : 1) : null; };

// GET /goldsrc -> today's gold & silver from more than one source, for the Gold page's comparison card (cached 5 min)
export async function goldSrcApi() {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/goldsrc");
  const hit = await cache.match(key); if (hit) return [await hit.json()];
  const y = async s => { const m = (await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(s)}?range=1d&interval=5m`, { headers: { "User-Agent": UA } })).json()).chart.result[0].meta; return { v: m.regularMarketPrice, t: m.regularMarketTime }; };
  const [dp, gc, si, fx] = await Promise.all([gold().catch(() => null), y("GC=F").catch(() => null), y("SI=F").catch(() => null), y("INR=X").catch(() => null)]);
  const OZ = 31.1034768, out = { t: new Date().toISOString(), src: [] };
  if (dp) out.src.push({ id: "dp", name: "dP Gold (Indian bullion, incl. 3% GST)", g24: dp.g24, g22: dp.g22, s: dp.s });
  if (gc && fx) out.src.push({ id: "intl", name: "International price in ₹ (COMEX × USD/INR, before import duty & GST)", g24: Math.round(gc.v * fx.v / OZ * 10), s: si ? Math.round(si.v * fx.v / OZ * 1000) : null, usd: { gold: gc.v, silver: si?.v ?? null, inr: fx.v } });
  if (!out.src.length) return [{ error: "no source answered" }, 502];
  await cache.put(key, new Response(JSON.stringify(out), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=300" } }));
  return [out];
}


// ---------- NSE's own quote service (the same one nseindia.com's stock page uses) ----------
const QC = new Map(); // per-instance: symbol -> { at, v }
const QEP = "/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=";
function seriesOf(sym) { const r = TR && TR.m.get(sym); return r && r.series ? [r.series] : ["EQ", "BE", "SM", "ST", "BZ", "IV", "RR"]; }
// a company's own NSE filings of the last two weeks (results, orders, board meetings, pledges...): the first place a move is explained
export async function nseFilings(sym) {
  const cookie = await nseCookie();
  const j = await nseJson("/api/corporate-announcements?index=equities&symbol=" + encodeURIComponent(sym), "/companies-listing/corporate-filings-announcements", cookie);
  const rows = Array.isArray(j) ? j : (j && j.data) || [], cut = Date.now() - 14 * 864e5;
  return rows.map(r => ({ what: String(r.desc || "").slice(0, 120), detail: String(r.attchmntText || "").replace(/\s+/g, " ").slice(0, 280), ts: Date.parse(String(r.an_dt || r.sort_date || "").replace(/-/g, " ")) || 0 }))
    .filter(r => r.what && (!r.ts || r.ts >= cut)).slice(0, 5);
}

export async function nseQuote(sym, cookie, maxAge = 900) {
  const c = QC.get(sym); if (c && Date.now() - c.at < maxAge) return c.v;
  cookie = cookie || await nseCookie();
  for (const se of seriesOf(sym)) {
    const j = await nseJson(QEP + se + "&symbol=" + encodeURIComponent(sym), "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null);
    const e = j?.equityResponse?.[0]; const ob = e?.orderBook, md = e?.metaData, ti = e?.tradeInfo;
    if (!ob || !md || !num(ob.lastPrice ?? md.closePrice)) continue;
    const c0 = num(ob.lastPrice) || num(md.closePrice); let pc = num(md.previousClose);
    // on a bonus/split ex-date NSE's previousClose is the old, unadjusted price; its own change figure is adjusted, so trust that
    const nch = num(md.change), npc = num(md.pChange);
    let pcFix = false;
    if (pc && nch != null && npc != null && Math.abs((c0 / pc - 1) * 100 - npc) > 15 && c0 - nch > 0) { pc = +(c0 - nch).toFixed(2); pcFix = true; }
    const b = [1, 2, 3, 4, 5].map(i => [num(ob["buyPrice" + i]), num(ob["buyQuantity" + i])]).filter(x => x[0]);
    const s = [1, 2, 3, 4, 5].map(i => [num(ob["sellPrice" + i]), num(ob["sellQuantity" + i])]).filter(x => x[0]);
    const v = { s: sym, series: se, c: c0, pc, pcFix, ch: pc ? +(c0 - pc).toFixed(2) : num(md.change), p: pc ? +((c0 / pc - 1) * 100).toFixed(2) : num(md.pChange),
      o: num(md.open), h: num(md.dayHigh), l: num(md.dayLow), avg: num(md.averagePrice), vol: num(ti?.totalTradedVolume), val: num(ti?.totalTradedValue), dlv: num(ti?.deliveryToTradedQuantity),
      depth: { b, s, tb: num(ob.totalBuyQuantity), ts: num(ob.totalSellQuantity) } };
    QC.set(sym, { at: Date.now(), v }); if (QC.size > 400) QC.delete(QC.keys().next().value);
    return v;
  }
  return null;
}
// 1-day chart from NSE (works for SME and new listings too); index charts by NSE index name
export async function nseDayChart(sym, idx) {
  const cookie = await nseCookie();
  let g = [];
  if (idx) g = (await nseJson(`/api/NextApi/apiClient?functionName=getGraphChart&type=${encodeURIComponent(sym)}&flag=1D`, "/", cookie))?.data?.grapthData || [];
  else for (const se of seriesOf(sym)) { // SME shares trade as SM/ST, some as BE
    g = (await nseJson(`/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolChartData&symbol=${encodeURIComponent(sym + se)}N&days=1D`, "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null))?.grapthData || [];
    if (g.length > 1) break;
  }
  const t = [], c = []; let last = 0;
  for (const r of g) { const ts = Math.floor(r[0] / 1000) - 19800, v = num(r[1]); if (!v || ts <= last) continue; last = ts; t.push(ts); c.push(v); } // NSE stamps are IST shown as UTC
  if (t.length < 2) return null;
  let prev = null;
  if (idx) { const r0 = g.find(r => num(r[3]) != null); if (r0) prev = +(num(r0[1]) - num(r0[3])).toFixed(2); }
  else { const q = await nseQuote(sym, cookie, 5000).catch(() => null); prev = q?.pc ?? null; }
  return { s: sym, r: "1d", t, c, prev, cur: c[c.length - 1], src: "nse" };
}
