// Live prices for the site, straight from the exchanges, so the site does not depend on
// GitHub's schedule for prices. One answer is shared by every visitor through Cloudflare's cache:
// at most one fetch to NSE a minute during market hours, whoever is looking.
//
//   GET /live -> { t, src, idx: { NIFTY: {c, p}, ... }, q: { SYMBOL: [last, %change, mcap ₹cr], ... } }

const NSE = "https://www.nseindia.com";
const UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36";
const IDXN = { "NIFTY 50": "NIFTY", "NIFTY BANK": "BANKNIFTY", "NIFTY MIDCAP 100": "MIDCAP", "NIFTY SMALLCAP 100": "SMALLCAP", "INDIA VIX": "VIX", "NIFTY IT": "NIFTYIT" };
const YIDX = { NIFTY: "^NSEI", SENSEX: "^BSESN", BANKNIFTY: "^NSEBANK", MIDCAP: "NIFTY_MIDCAP_100.NS", SMALLCAP: "^CNXSC", VIX: "^INDIAVIX", NIFTYIT: "^CNXIT" };
const SERIES = new Set(["EQ", "BE", "BZ", "SM", "ST"]);

const IST = () => new Date(Date.now() + 330 * 60000);
function marketOpen() {
  const n = IST(), d = n.getUTCDay(), m = n.getUTCHours() * 60 + n.getUTCMinutes();
  return d > 0 && d < 6 && m >= 9 * 60 && m <= 15 * 60 + 40;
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

async function fromNse() {
  const cookie = await nseSession();
  const [st, ai] = await Promise.all([
    nseJson("/api/live-analysis-stocksTraded", "/market-data/stocks-traded", cookie),
    nseJson("/api/allIndices", "/market-data/live-market-indices", cookie).catch(() => null),
  ]);
  const rows = st?.total?.data || [];
  const q = {};
  for (const r of rows) {
    if (!SERIES.has(r.series) || /-RE\d*$/.test(r.symbol)) continue; // rights entitlements are not shares
    const c = num(r.lastPrice), p = num(r.pchange);
    if (c == null || p == null) continue;
    const mc = num(r.totalMarketCap);
    q[r.symbol] = mc ? [c, +p.toFixed(2), Math.round(mc / 100)] : [c, +p.toFixed(2)];
  }
  const idx = {};
  for (const r of ai?.data || []) {
    const k = IDXN[r.index];
    if (k && num(r.last) != null) idx[k] = { c: num(r.last), p: +num(r.percentChange).toFixed(2) };
  }
  if (Object.keys(q).length < 500) throw new Error("NSE gave " + Object.keys(q).length + " stocks");
  return { q, idx };
}

async function yahooIdx(keys) {
  const out = {};
  await Promise.all(keys.map(async k => {
    try {
      const j = await (await fetch(`https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(YIDX[k])}?range=1d&interval=5m`, { headers: { "User-Agent": UA } })).json();
      const m = j.chart.result[0].meta, c = m.regularMarketPrice, pv = m.chartPreviousClose ?? m.previousClose;
      if (c && pv) out[k] = { c: +c.toFixed(2), p: +((c / pv - 1) * 100).toFixed(2) };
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
async function tradedRow(sym, cookie) {
  if (!TR || Date.now() - TR.at > 3000) {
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
      for (const r of ai?.data || []) { const k = IDXN[r.index]; if (k) idx[k] = { c: num(r.last), p: +num(r.percentChange).toFixed(2) }; }
      Object.assign(idx, await yahooIdx(["SENSEX"]));
      return { t: new Date().toISOString(), open: marketOpen(), idx };
    }
    // NSE's per-stock quote page refuses Cloudflare (403), so read the whole live list (one NSE call every 3 s shared by everyone)
    const r = await tradedRow(sym, cookie);
    if (r) { const c = num(r.lastPrice), pc = num(r.previousClose) ?? (c != null && num(r.change) != null ? c - num(r.change) : null);
      return { s: sym, t: new Date().toISOString(), at: null, open: marketOpen(), c, ch: num(r.change) ?? (pc != null ? +(c - pc).toFixed(2) : null),
        p: +num(r.pchange).toFixed(2), pc, src: "nse" }; }
    const j = await nseJson("/api/quote-equity?symbol=" + encodeURIComponent(sym), "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null);
    const p = j?.priceInfo;
    if (!p || num(p.lastPrice) == null) return await yahooTick(sym);
    return { s: sym, t: new Date().toISOString(), at: j?.metadata?.lastUpdateTime || null, open: marketOpen(),
      c: num(p.lastPrice), ch: num(p.change), p: +num(p.pChange).toFixed(2), pc: num(p.previousClose), o: num(p.open),
      h: num(p.intraDayHighLow?.max), l: num(p.intraDayHighLow?.min) };
  };
  try { body = await go(false); } catch { try { body = await go(true); } catch (e) { return [{ error: String(e.message || e).slice(0, 80) }, 502]; } }
  ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${body.open ? 2 : 60}` } })));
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

/* Chart from NSE itself, for stocks Yahoo Finance doesn't carry (mostly SME and new listings). */
const DAYS = { "5d": 7, "5dm": 7, "1mo": 32, "3mo": 95, "6mo": 185, "1y": 370, "2y": 735, "5y": 1830, "max": 1830 };
const dmy = d => `${String(d.getUTCDate()).padStart(2, "0")}-${String(d.getUTCMonth() + 1).padStart(2, "0")}-${d.getUTCFullYear()}`;
export async function nseChart(sym, r, ohlc) {
  const cookie = await nseCookie();
  const r2 = x => Math.round(x * 100) / 100;
  if (r === "1d" || r === "1dm") {
    for (const suf of ["EQN", "SMN", "STN", "BEN", "BZN"]) {
      const j = await nseJson("/api/chart-databyindex?index=" + encodeURIComponent(sym + suf), "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null);
      const g = j?.grapthData || j?.graphData;
      if (!Array.isArray(g) || g.length < 2) continue;
      const t = g.map(p => Math.floor(p[0] / 1000) - 19800), c = g.map(p => r2(p[1])); // NSE stamps IST as if UTC
      const row = await tradedRow(sym, cookie).catch(() => null);
      const prev = row ? (num(row.previousClose) ?? (num(row.lastPrice) - num(row.change))) : c[0];
      return { s: sym + ".NS", r, t, c, ...(ohlc ? { o: c.slice(), h: c.slice(), l: c.slice(), v: c.map(() => 0) } : {}), cur: c[c.length - 1], prev, src: "NSE" };
    }
    return null;
  }
  const days = DAYS[r] || 370, to = new Date(), rows = [];
  for (let back = 0; back < days; back += 365) { // NSE gives at most a year per request
    const end = new Date(to - back * 864e5), start = new Date(to - Math.min(days, back + 365) * 864e5);
    const j = await nseJson(`/api/historical/cm/equity?symbol=${encodeURIComponent(sym)}&series=${encodeURIComponent('["EQ","SM","ST","BE","BZ"]')}&from=${dmy(start)}&to=${dmy(end)}`,
      "/get-quotes/equity?symbol=" + encodeURIComponent(sym), cookie).catch(() => null);
    if (!j?.data?.length) break;
    rows.push(...j.data);
  }
  if (rows.length < 2) return null;
  const seen = new Set(), D = rows.map(x => ({ t: Math.floor(Date.parse(x.CH_TIMESTAMP || x.mTIMESTAMP) / 1000), o: num(x.CH_OPENING_PRICE), h: num(x.CH_TRADE_HIGH_PRICE), l: num(x.CH_TRADE_LOW_PRICE), c: num(x.CH_CLOSING_PRICE), v: num(x.CH_TOT_TRADED_QTY) || 0 }))
    .filter(x => x.t && x.c != null && !seen.has(x.t) && seen.add(x.t)).sort((a, b) => a.t - b.t);
  if (D.length < 2) return null;
  const hi = Math.max(...D.map(x => x.h ?? x.c)), lo = Math.min(...D.map(x => x.l ?? x.c));
  return { s: sym + ".NS", r, t: D.map(x => x.t), c: D.map(x => r2(x.c)), ...(ohlc ? { o: D.map(x => r2(x.o ?? x.c)), h: D.map(x => r2(x.h ?? x.c)), l: D.map(x => r2(x.l ?? x.c)), v: D.map(x => x.v) } : {}),
    cur: D[D.length - 1].c, prev: D[0].c, hi52: r === "1y" ? hi : undefined, lo52: r === "1y" ? lo : undefined, ccy: "INR", src: "NSE" };
}

export async function nseProbe(path) { // temporary check of which NSE pages answer from here
  const c = await nseCookie();
  const r = await fetch(NSE + path, { headers: { "User-Agent": UA, Accept: "application/json, text/plain, */*", "Accept-Language": "en-IN,en;q=0.9", Referer: NSE + "/get-quotes/equity?symbol=RAPPID", Cookie: c } });
  return { status: r.status, body: (await r.text()).slice(0, 300) };
}
