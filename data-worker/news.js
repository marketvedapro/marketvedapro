// Market news straight from Google News RSS, refreshed every 3 minutes (the GitHub data file only updates hourly).
const Q = [["Markets", "sensex nifty stock market"], ["IPO", "IPO GMP subscription India"], ["Results", "quarterly results shares"], ["Economy", "RBI rupee India economy"], ["Stocks", "NSE stock shares surge OR falls"]];
const ent = s => s.replace(/<!\[CDATA\[|\]\]>/g, "").replace(/&amp;/g, "&").replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&quot;/g, '"').replace(/&#39;|&apos;/g, "'").trim();
const tag = (x, t) => { const m = x.match(new RegExp(`<${t}[^>]*>([\\s\\S]*?)</${t}>`)); return m ? ent(m[1]) : ""; };
export async function newsApi(ctx) {
  const cache = caches.default, key = new Request("https://marketvedapro-data.cache/news-v1");
  const hit = await cache.match(key);
  if (hit) return [await hit.json()];
  const seen = new Set(), out = [];
  await Promise.all(Q.map(async ([g, q]) => {
    try {
      const u = "https://news.google.com/rss/search?" + new URLSearchParams({ q: q + " when:1d", hl: "en-IN", gl: "IN", ceid: "IN:en" });
      const t = await (await fetch(u, { headers: { "User-Agent": "Mozilla/5.0" }, cf: { cacheTtl: 120 } })).text();
      for (const it of (t.match(/<item>[\s\S]*?<\/item>/g) || []).slice(0, 8)) {
        let title = tag(it, "title"); const src = tag(it, "source"), link = tag(it, "link"), ts = Date.parse(tag(it, "pubDate")) || 0;
        if (src && title.endsWith(" - " + src)) title = title.slice(0, -(src.length + 3));
        if (!title || seen.has(title)) continue; seen.add(title);
        out.push({ tag: g, t: title, s: src, u: link, ts });
      }
    } catch (e) { /* one feed failing is fine */ }
  }));
  out.sort((a, b) => b.ts - a.ts);
  const body = { t: new Date().toISOString(), news: out.slice(0, 30) };
  if (body.news.length > 3) ctx.waitUntil(cache.put(key, new Response(JSON.stringify(body), { headers: { "Content-Type": "application/json", "Cache-Control": "public, max-age=180" } })));
  return [body];
}
