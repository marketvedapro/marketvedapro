// Market news straight from Google News RSS, refreshed every 3 minutes (the GitHub data file only updates hourly).
const Q = [["Markets", "sensex nifty stock market"], ["IPO", "IPO GMP subscription India"], ["Results", "quarterly results shares"], ["Economy", "RBI rupee India economy"], ["Stocks", "NSE stock shares surge OR falls"]];
const ent = s => s.replace(/<!\[CDATA\[|\]\]>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'").trim();
const tag = (x, t) => { const m = x.match(new RegExp(`<${t}[^>]*>([\\s\\S]*?)</${t}>`)); return m ? ent(m[1]) : ""; };
let BUSY = 0;
export async function newsApi(ctx) {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/news-v2");
  const hit = await cache.match(key);
  if (hit) return [await hit.json()];
  // a slow feed must not keep the reader waiting: give the last headlines at once and fetch new ones behind them
  const last = await cache.match(new Request("https://marketvedapro-data.cache/news-last"));
  if (last) { const b = await last.json(); if (Date.now() - Date.parse(b.t) < 6 * 36e5) {
    if (Date.now() - BUSY > 15000) { BUSY = Date.now(); ctx.waitUntil(newsFresh(ctx, cache, key).catch(() => 0)); }
    return [b]; } }
  return newsFresh(ctx, cache, key);
}
async function newsFresh(ctx, cache, key) {
  // all feeds at once, 7 seconds at most: one slow feed must not hold back the page
  const old = new Request("https://marketvedapro-data.cache/news-last"), seen = new Set(), out = [];
  const feeds = await Promise.all(Q.map(async ([g, q]) => {
    try {
      const u = "https://news.google.com/rss/search?" + new URLSearchParams({ q: q + " when:1d", hl: "en-IN", gl: "IN", ceid: "IN:en" });
      return [g, await (await fetch(u, { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 120 }, signal: AbortSignal.timeout(7000) })).text()];
    } catch { return [g, ""]; }
  }));
  for (const [g, t] of feeds) {
      for (const it of (t.match(/<item>[\s\S]*?<\/item>/g) || []).slice(0, 8)) {
        let title = tag(it, "title"); const src = tag(it, "source"), link = tag(it, "link"), ts = Date.parse(tag(it, "pubDate")) || 0;
        if (src && title.endsWith(" - " + src)) title = title.slice(0, -(src.length + 3));
        if (!title || seen.has(title)) continue; seen.add(title);
        out.push({ tag: g, t: title, s: src, u: link, ts });
      }
  }
  // a feed that failed or was slow keeps its own last headlines (up to a day old): first ours, else the hourly data file's
  const miss = Q.map(q => q[0]).filter(g => !out.some(o => o.tag === g));
  if (miss.length) {
    const put = L => { for (const n of L || []) if (miss.includes(n.tag) && n.ts > Date.now() - 864e5 && !seen.has(n.t)) { seen.add(n.t); out.push(n); } };
    try { const o = await cache.match(old); if (o) put((await o.json()).news); } catch {}
    if (miss.some(g => !out.some(o => o.tag === g))) try {
      const L = (await (await fetch("https://marketvedapro.com/data/legacy.json", { cf: { cacheTtl: 600 }, signal: AbortSignal.timeout(4000) })).json()).news || [];
      put(L.map(n => ({ tag: n.tag, t: n.t, s: n.s, u: n.u, ts: n.ts || Date.parse(String(n.d || "").replace(/^(\d+ \w+), /, "$1 " + new Date(Date.now() + 198e5).getUTCFullYear() + " ") + " GMT+0530") || 0 })));
    } catch {}
  }
  out.sort((a, b) => b.ts - a.ts);
  const body = { t: new Date().toISOString(), news: out.slice(0, 36) };
  if (body.news.length > 3) ctx.waitUntil(cache.put(old, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=86400" } })));
  if (body.news.length > 3) ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=180" } })));
  return [body];
}

// Recent headlines about one company (Arth's "why is X falling/rising" answers and the stock page). Cached 5 minutes per company.
async function gnews(q, fresh) {
  const u = "https://news.google.com/rss/search?" + new URLSearchParams({ q, hl: "en-IN", gl: "IN", ceid: "IN:en" });
  const r = await fetch(u, { headers: { "User-Agent": fresh ? "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36" : "Mozilla/5.0" }, cf: { cacheTtl: fresh ? 0 : 120 }, signal: AbortSignal.timeout(4000) });
  const t = await r.text(), out = [];
  for (const it of (t.match(/<item>[\s\S]*?<\/item>/g) || []).slice(0, 25)) {
    let title = tag(it, "title"); const src = tag(it, "source"), u = tag(it, "link"), ts = Date.parse(tag(it, "pubDate")) || 0;
    if (src && title.endsWith(" - " + src)) title = title.slice(0, -(src.length + 3));
    if (title && !out.some(o => o.t === title)) out.push({ t: title, s: src, u, ts });
  }
  return out;
}
export async function stockNews(name, sym) {
  const short = String(name || sym).replace(/\b(limited|ltd\.?|india|industries)\b/gi, "").replace(/\s+/g, " ").trim() || sym;
  const key = new Request("https://marketvedapro-data.cache/snews4?q=" + encodeURIComponent(short)), cache = caches.default;
  const hit = await cache.match(key); if (hit) return hit.json();
  const cut = Date.now() - 7 * 864e5, first = short.toLowerCase().split(" ")[0], errs = [];
  let out = [];
  const add = L => { for (const n of L) { const t = n.t.toLowerCase();
    if ((!n.ts || n.ts >= cut) && (t.includes(first) || t.includes(String(sym).toLowerCase())) && !out.some(o => o.t === n.t)) out.push(n); } };
  const ask = (qs, fresh) => Promise.all(qs.map(q => gnews(q, fresh).catch(e => { errs.push(String(e && e.message || e).slice(0, 80)); return []; }))).then(r => r.forEach(add));
  await ask([`${short} share when:2d`, `"${short}" (share OR stock OR shares) when:7d`]);
  // Google sometimes answers a Cloudflare address with an empty or thin feed: ask again, uncached and worded differently
  if (out.length < 5) await ask([`${short} shares today`, `${short} share price news`], true);
  // Bing only when Google gave nothing. Its times are US Pacific time wrongly marked GMT.
  if (!out.length) try {
    const t = await (await fetch("https://www.bing.com/news/search?" + new URLSearchParams({ q: `${short} share`, format: "rss", mkt: "en-IN" }), { headers: { "User-Agent": "Mozilla/5.0" }, signal: AbortSignal.timeout(4000) })).text();
    const off = ts => { const d = new Date(ts), z = d.toLocaleString("en-US", { timeZone: "America/Los_Angeles" }); return Math.round((Date.parse(d.toLocaleString("en-US", { timeZone: "UTC" })) - Date.parse(z)) / 36e5) * 36e5; };
    add((t.match(/<item>[\s\S]*?<\/item>/g) || []).slice(0, 12).map(it => { const ts = Date.parse(tag(it, "pubDate")) || 0; return { t: tag(it, "title"), s: tag(it, "News:Source") || tag(it, "source"), u: tag(it, "link"), ts: ts ? Math.min(Date.now(), ts + off(ts)) : 0 }; }).filter(n => n.t));
  } catch (e) { errs.push("bing: " + String(e && e.message || e).slice(0, 80)); }
  if (!out.length && errs.length) throw new Error(errs.join("; "));
  out.sort((a, b) => b.ts - a.ts);
  const body = out.slice(0, 14);
  if (body.length) await cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": `public, max-age=${body.length > 4 ? 300 : 90}` } })).catch(() => 0);
  return body;
}
