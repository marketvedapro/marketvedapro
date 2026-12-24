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
export default {
  async fetch(req, env) {
    const url = new URL(req.url), p = url.pathname;
    if (p === "/robots.txt") return new Response("User-agent: *\nDisallow: /\n", { headers: { "Content-Type": "text/plain" } });
    if (p.startsWith("/svc/")) {
      const q = p.slice(4);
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
