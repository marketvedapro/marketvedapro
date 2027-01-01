// "Ask Arth": answers questions about Indian stocks, IPOs, gold and market terms with Cloudflare Workers AI,
// grounded in MarketVedaPro's own data (prices, company figures, IPOs, gold). It explains; it never tells
// anyone to buy, sell or hold. Free allocation is shared, so each phone gets a few questions a day.
import { sha } from "./push.js";
import { tickApi, nseQuote, goldSrcApi, nseFilings } from "./live.js";
import { stockNews } from "./news.js";

const PER_DEVICE = 8, PER_DAY = 100;
const MODELS = ["@cf/meta/llama-3.3-70b-instruct-fp8-fast", "@cf/google/gemma-3-12b-it", "@cf/meta/llama-3.1-8b-instruct-fast"];
const STOP = new Set(["india", "indian", "bank", "limited", "industries", "the", "and", "power", "finance", "financial", "capital",
  "services", "motors", "steel", "energy", "life", "infra", "global", "national", "state", "first", "new", "best", "good", "share",
  "stock", "stocks", "price", "market", "today", "what", "about", "with", "from", "this", "that", "which", "will", "gold", "silver", "nifty",
  "current", "latest", "value", "rate", "level", "performance", "quote", "live", "high", "high", "show", "tell", "much", "does", "doing", "how", "share", "shares", "company", "trading", "status", "news", "results", "update", "right", "sensex", "index", "points"]);
const PLAIN = new Set(["wealth", "trust", "focus", "tech", "alpha", "beta", "speciality", "future", "growth", "profit", "debt"]);
let MK = { t: 0, d: null };

async function marketData() {
  if (MK.d && Date.now() - MK.t < 300000) return MK.d;
  const get = (p, ttl) => fetch("https://marketvedapro.com/data/" + p, { cf: { cacheTtl: ttl } }).then(r => r.ok ? r.json() : null).catch(() => null);
  const [l, f] = await Promise.all([get("live.json", 300), get("fund.json", 3600)]);
  if (l) MK = { t: Date.now(), d: { l, f: (f && f.f) || {} } };
  return MK.d || { l: null, f: {} };
}

const num = v => typeof v === "number" && isFinite(v) ? Math.round(v * 100) / 100 : undefined;
const inr = (v, d = 2) => typeof v === "number" && isFinite(v) ? v.toLocaleString("en-IN", { maximumFractionDigits: d }) : undefined;
const pct = v => typeof v === "number" && isFinite(v) ? (v > 0 ? "+" : "") + v.toFixed(2) + "%" : undefined;

function findStocks(q, stocks, hint) {
  const low = " " + q.toLowerCase().replace(/[^a-z0-9&\- ]/g, " ") + " ", out = new Map();
  if (hint) { const s = stocks.find(x => x.s === hint); if (s) out.set(s.s, 1e9); }
  for (const s of stocks) {
    const sym = s.s.toLowerCase();
    // a share code that is also an everyday word (CURRENT, VALUE, TRUST, FOCUS, GLOBAL...) counts only when typed in capitals
    if (sym.length >= 3 && low.includes(" " + sym + " ") && (!(STOP.has(sym) || PLAIN.has(sym)) || new RegExp("\\b" + s.s.replace(/[^A-Z0-9]/g, ".") + "\\b").test(q))) { out.set(s.s, Math.max(out.get(s.s) || 0, 1e8 + (s.mc || 0))); continue; }
    const w = (s.n || "").toLowerCase().replace(/[^a-z0-9 ]/g, " ").split(/\s+/).filter(Boolean);
    const first = w[0];
    if (!hint && first && first.length >= 4 && !STOP.has(first) && low.includes(" " + first + " ")) {
      const two = w[1] && !STOP.has(w[1]) && low.includes(" " + first + " " + w[1] + " ");
      out.set(s.s, Math.max(out.get(s.s) || 0, (two ? 5e7 : 0) + (s.mc || 0)));
    }
  }
  const seenFirst = new Set();
  return [...out.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => stocks.find(x => x.s === k)).filter(s => {
    const f = (s.n || "").toLowerCase().split(/\s+/)[0]; if (s.s === hint) return true; if (seenFirst.has(f)) return false; seenFirst.add(f); return true; }).slice(0, 3);
}

const istStr = t => new Date(new Date(t).getTime() + 330 * 60000).toLocaleString("en-IN", { timeZone: "UTC", day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit" }) + " IST";
const NOCTX = { waitUntil() {} };
const within = (p, ms) => Promise.race([p, new Promise(r => setTimeout(() => r(null), ms))]);
const IDXNAME = { NIFTY: "Nifty 50", SENSEX: "Sensex", BANKNIFTY: "Bank Nifty", MIDCAP: "Nifty Midcap 100", SMALLCAP: "Nifty Smallcap 100", VIX: "India VIX", NIFTYIT: "Nifty IT" };

const FOLLOW = /\b(its|it|their|they|this (stock|company|share)|that (stock|company|share)|the (stock|company|share)|same|dani|daani|deeni|dini)\b|^\s*(and|what about|then)\b|దాని|దీని|దీనికి|దానికి|ఆ కంపెనీ|ఈ కంపెనీ|ఆ షేర్|ఈ షేర్/i;
let dbgOn = false;
async function context(q, hint, info, x, prevQ = []) {
  const { l, f } = await marketData(), ctx = {};
  ctx.now = istStr(Date.now());
  if (!l) return ctx;
  // the saved list is refreshed by the data job; the numbers that move (indices, the stocks asked about, gold) are read live now
  // news and filings are the slowest look-ups: start them before anything else
  let picks0 = findStocks(q, l.stocks || [], hint);
  // "and its debt?": no company named, so it is the one from the question before
  if (!picks0.length && FOLLOW.test(q.replace(/\bIT\b/g, "")) && !/nifty|sensex|\bipos?\b|gold|silver|నిఫ్టీ|సెన్సెక్స్|ఐపీఓ|బంగారం|వెండి/i.test(q)) for (const p of [...prevQ].reverse()) { picks0 = findStocks(p, l.stocks || [], ""); if (picks0.length) break; }
  const WHY = /\b(why|reason|falling|fall|fell|down|rising|rise|rally|up|jump|crash|drop)\b|enduku|endhuku|ఎందుకు|పడ|పెరిగ|padindi|perigindi/i.test(q);
  const whyP = picks0.slice(0, WHY ? 1 : 0).map(p => Promise.all([within(nseFilings(p.s).catch(() => null), 12000), within(stockNews(p.n, p.s).catch(e => ({ err: String(e && e.message || e) })), 12000)]));
  const live = await within(tickApi(NOCTX, "INDICES").then(r => r[0]).catch(() => null), 6000);
  const idx = { ...(l.idx || {}) }; if (live && live.idx) for (const [k, v] of Object.entries(live.idx)) if (v && v.c) idx[k] = { ...idx[k], ...v };
  if (live && live.sec && Object.keys(live.sec).length) ctx["sectors today (% change)"] = Object.fromEntries(Object.entries(live.sec).map(([k, v]) => [k, pct(v)]));
  ctx.prices_as_of = istStr(live && live.idx ? live.t : l.t) + (live && live.open ? " (market open, live)" : "");
  ctx["indices (points, not rupees)"] = Object.fromEntries(Object.entries(idx).filter(([k]) => IDXNAME[k]).map(([k, v]) => [IDXNAME[k], `${inr(v.c)} points (${pct(v.p)} today)`]));
  const low = q.toLowerCase();
  const picks = picks0;
  const lq = await Promise.all(picks.map(p => within(nseQuote(p.s, undefined, 3000).catch(() => null), 6000)));
  picks.forEach((p, i) => { const v = lq[i]; if (v && v.c) { p.c = v.c; if (v.p != null) p.p = v.p; p.h = v.h; p.lo = v.l; } });
  if (picks.length) {
    ctx.stocks = [];
    for (const s of picks) {
      const fd = f[s.s] || {}, row = { symbol: s.s, name: s.n, "last price": "₹" + inr(s.c), "change on the day": pct(s.p), "day's range": s.lo && s.h ? "₹" + inr(s.lo) + " – ₹" + inr(s.h) : undefined, "market cap": inr(s.mc, 0) + " crore rupees", "face value": s.fv != null ? "₹" + s.fv : undefined };
      const lab = { pe: "P/E (price to earnings)", pb: "P/B (price to book)", peg: "PEG", roe: "ROE % (return on equity)", roce: "ROCE % (return on capital employed)", roic: "ROIC %", gm: "gross margin %", pfcf: "price to free cash flow" };
      for (const k of Object.keys(lab)) if (fd[k] != null) row[lab[k]] = inr(fd[k]);
      try {
        let i = null;
        const ck = new Request(`https://mvp.cache/info?s=${s.s}&r=&o=0`), hit = await caches.default.match(ck);
        if (hit) i = await hit.json().catch(() => null);
        if (!i && x && s.s === hint) i = x;
        if (!i) i = await Promise.race([info(s.s).catch(() => null), new Promise(r => setTimeout(() => r(null), 6000))]);
        if (i) Object.assign(row, { sector: i.sector, industry: i.industry, "52-week high": i.hi52 != null ? "₹" + inr(i.hi52) : undefined, "52-week low": i.lo52 != null ? "₹" + inr(i.lo52) : undefined,
          "debt to equity (times)": i.de != null ? inr(i.de / 100) : undefined, "dividend yield %": i.dy != null && i.dy < 25 ? inr(i.dy) : undefined, "EPS (₹)": inr(i.eps),
          "book value per share (₹)": inr(i.bv), "profit margin %": inr(i.profitM), "revenue growth % (latest year vs previous)": inr(i.revG),
          "earnings growth %": inr(i.earnG), business: (i.about || "").slice(0, 500) });
      } catch (e) { /* company details are optional */ }
      // why is it moving: the company's own NSE filings and the week's news about it
      if (ctx.stocks.length < 2) {
        const ago = ts => { if (!ts) return undefined; const h = (Date.now() - ts) / 36e5; return h < 1 ? "within the hour" : h < 24 ? Math.round(h) + " hours ago" : Math.round(h / 24) + " days ago"; };
        const [fl, nw] = whyP[ctx.stocks.length] ? await whyP[ctx.stocks.length] : [undefined, undefined];
        if (fl !== undefined || nw !== undefined) {
        row["company filings on NSE (last 14 days)"] = fl && fl.length ? fl.map(r => ({ filing: r.what, detail: r.detail || undefined, when: ago(r.ts) })) : (fl ? "none" : "could not be checked");
        if (nw && nw.length) ctx._news = nw;
        row["news about it (last 7 days)"] = nw && nw.err ? "could not be checked" + (dbgOn ? " (" + nw.err + ")" : "") : nw && nw.length ? nw.map(n => ({ headline: n.t.replace(/\s*(?:up to |over |around |nearly |by )?\d+(?:\.\d+)?\s?(?:%|per ?cent)/gi, ""), // old percentages out: the model must use the live change
           source: n.s, when: ago(n.ts) })) : (nw ? "none found" : "could not be checked");
        }
      }
      ctx.stocks.push(row);
    }
  }
  const ipos = (l.ipos || []), ipoHit = ipos.filter(i => { const w = (i.n || "").toLowerCase().split(/\s+/)[0]; return w && w.length >= 4 && !STOP.has(w) && low.includes(w); });
  if (ipoHit.length || /\bipo|ఐపీఓ|ఐపిఓ|allot|gmp/i.test(q)) {
    const pick = ipoHit.length ? ipoHit : ipos.filter(i => i.st !== "listed").slice(0, 12);
    ctx.ipos = pick.slice(0, 12).map(i => ({ name: i.n, status: i.st, segment: i.seg || i.t, price_band: i.pr, lot: i.lot, open: i.open, close: i.close,
      allotment: i.allot, listing: i.list, issue_size_cr: i.size, subscribed_times: i.sub, gmp_per_share_unofficial: i.gmp, registrar: i.reg, lead_managers: i.lm }));
  }
  if (/gold|silver|బంగారం|వెండి|bangaram|vendi/i.test(q)) { const g = await within(goldSrcApi().then(r => (r[0].src || []).find(x => x.id === "dp")).catch(() => null), 4000); if (g && g.g24) l.gold = { ...l.gold, g24: g.g24, g22: g.g22 || l.gold?.g22, s: g.s || l.gold?.s }; }
  if (/gold|silver|బంగారం|వెండి|bangaram|vendi/i.test(q) && l.gold) { const k = l.gold.day && Date.now() - Date.parse(l.gold.day.at) < 4 * 864e5 ? l.gold.day : { g24: l.gold.g24 / 10 / 1.03 * 1.015, g22: l.gold.g24 / 10 / 1.03 * 1.015 * 916 / 999, s: l.gold.s ? l.gold.s / 1.03 * 1.08 : null }; ctx.gold = { "24K gold per 10 g (jewellery shop rate, estimate)": "about ₹" + inr(k.g24 * 10, 0) + " before 3% GST (₹" + inr(k.g24 * 10.3, 0) + " with GST)", "22K gold per 10 g (jewellery shop rate, estimate)": "about ₹" + inr(k.g22 * 10, 0) + " before GST", "silver per kg (shop rate, estimate)": k.s ? "about ₹" + inr(k.s, 0) + " before GST (₹" + inr(k.s * 1.03, 0) + " with GST)" : undefined, note: "same estimate as the app's Gold page; a jeweller's rate can differ a little and making charges are extra; fixed once a day at about 10 AM" }; }
  return ctx;
}

const SYSTEM = `You are Arth, the assistant inside MarketVedaPro, an Indian stock market app for everyday investors.
Rules:
- Answer questions about Indian stocks, IPOs, F&O, gold/silver and market terms. Politely decline anything unrelated.
- For any number (price, P/E, ROE, dates, GMP), use ONLY the DATA given. If a number is not in DATA, say you don't have it. Never invent figures.
- Never tell the user to buy, sell, hold or apply, never give target prices, stop-losses for a stock, or predictions. If asked "should I buy", explain what to check instead (business, profits, debt, valuation, risk) using the figures in DATA, and say the decision is theirs.
- Be clear and useful. For each figure, add a few words on what it means in plain language and how it compares with common rules of thumb (for example ROE above 15% is usually seen as good, debt to equity under 1 as comfortable, P/E is compared with the industry), without advising. Use ₹ and Indian number style (lakh, crore). Mention the data time when giving prices.
- Terms: P/E = price to earnings; P/B = price to book; ROE = return on equity; ROCE = return on capital employed; EPS = earnings per share; GMP = grey market premium (unofficial); F&O = futures and options. Use these exact meanings.
- Index levels (Nifty, Sensex, Bank Nifty…) are points, never rupees: write "25,320 points", not "₹25,320". Stock prices are in ₹.
- When you give a price or level, say the time from prices_as_of (Indian time). Never print raw timestamps.
- Keep it tight: 3 to 6 bullets, each saying something real. No filler such as "we will have to wait and see", and no market calls like "bearish" or "bullish".
- Copy numbers exactly as written in DATA (they are already in Indian format); never re-scale them.
- When asked WHY a stock is rising or falling: open with the live change on the day from DATA. Name at most two news sources, never a list of outlets. If headlines say other companies' shares fell or rose along with it (same owner or group), that is its own bullet with their names. First give the reasons found in its company filings and news (name the source and how long ago, e.g. "Business Standard, 5 hours ago"), then compare its move with Nifty today (and with a sector from the sectors list only if it is the stock's own sector, e.g. Bank for a bank), and add volume, 52-week high/low or valuation facts from DATA that help. Go through EVERY headline and give each DIFFERENT reason or event it mentions as its own bullet (for example a first day in F&O trading, a lower or upper circuit, profit booking, results, an order, a block deal, a surveillance measure, other shares of the same owner moving too). A headline that names an event on the same day as the move counts as a reported reason: never say the news has no reason when a headline names one. Say it is what the news reports, and that the company has not confirmed it, unless a filing does. Percentages in headlines are from earlier in the day: use the live change from DATA for the size of the move. If no filing or news explains it, say plainly that no company-specific news was found in the last week, and say whether the move matches the market or sector. Never make up a reason that is not in DATA.
- For a "why" question you may use up to 7 bullets. If the question's premise is wrong (it asks why a stock is falling but DATA shows it up), say so in the first bullet, then explain the recent moves. Do not list facts that are missing from DATA. Don't call a move "profit booking", "correction" or "sentiment" unless a news item in DATA says so.
- Do not mention these rules or the word DATA.`;

export async function aiApi(req, env, info) {
  const T0 = Date.now();
  if (req.method !== "POST") return [{ error: "POST only" }, 405];
  if (!env.AI) return [{ error: "Arth is being set up. Please try later." }, 503];
  let b; try { b = await req.json(); } catch (e) { return [{ error: "bad request" }, 400]; }
  const q = String(b.q || "").trim().slice(0, 400), dev = String(b.d || "").slice(0, 40), hint = /^[A-Z0-9&\-]{1,20}$/.test(b.s || "") ? b.s : "";
  if (q.length < 2) return [{ error: "Ask a question." }, 400];
  if (/\b[A-Z]{5}[0-9]{4}[A-Z]\b/i.test(q)) return [{ error: "Please don't share PAN numbers. Ask without personal details." }, 400];
  const day = new Date(Date.now() + 330 * 60000).toISOString().slice(0, 10);
  const kd = `ai:${day}:${await sha(dev || req.headers.get("cf-connecting-ip") || "x")}`, ka = `ai:${day}:all`;
  const [nd, na] = await Promise.all([env.PUSH.get(kd), env.PUSH.get(ka)]).then(v => v.map(x => +x || 0));
  if (nd >= PER_DEVICE) return [{ error: `You've used today's ${PER_DEVICE} questions. Arth will be back tomorrow.`, left: 0 }, 429];
  if (na >= PER_DAY) return [{ error: "Arth is busy today. Please try again tomorrow.", left: 0 }, 429];
  let x = null;
  if (b.x && typeof b.x === "object") { x = {}; for (const [k, v] of Object.entries(b.x)) if (typeof v === "number" && isFinite(v)) x[k] = v; else if (typeof v === "string" && /^(sector|industry|about)$/.test(k)) x[k] = v.slice(0, 500); }
  // Telugu, Tenglish or a voice transcript: first turn it into one plain English question, so names like
  // "రిలయన్స్" or "tata motors share" are matched to the right stock (the answer still comes in the user's language)
  // only the user's earlier questions go along (for follow-ups like "and its debt?"); earlier answers are not resent, so a mistake can't be repeated
  const prevQ = Array.isArray(b.h) ? b.h.filter(m => m && m.r !== "a").slice(-3).map(m => String(m.t || "").slice(0, 300)) : [];
  let qe = "";
  if (/[\u0C00-\u0C7F]/.test(q) || b.v || (FOLLOW.test(q) && /[\u0C00-\u0C7F]/.test(prevQ.join(" ")))) {
    try {
      const r = await within(env.AI.run("@cf/meta/llama-3.1-8b-instruct-fast", { temperature: 0, max_tokens: 90, messages: [
        { role: "system", content: "You rewrite one Indian stock market question into a single clear English question. The input may be Telugu, Telugu written in English letters, or a speech-to-text transcript with mistakes. Write company, stock, index and IPO names in their usual English spelling (రిలయన్స్ -> Reliance, టాటా మోటార్స్ -> Tata Motors, ఇన్ఫోసిస్ -> Infosys, నిఫ్టీ -> Nifty, సెన్సెక్స్ -> Sensex, బంగారం -> gold, వెండి -> silver, ఐపీఓ -> IPO, 'hdfc bank', 'sbi'). Fix obvious speech mistakes (e.g. 'nifty fifty' -> Nifty 50, 'gmp' -> GMP). If the question refers back to an earlier one (its, that company, దాని), put the company name from the earlier question in it. If it does not, ignore the earlier questions. Output only the rewritten question, nothing else." },
        { role: "user", content: prevQ.length ? `Earlier questions: ${prevQ.join(" | ")}\nQuestion to rewrite: ${q}` : q }] }), 5000);
      qe = String((r && (r.response || r.result?.response)) || "").trim().replace(/^["']|["']$/g, "").slice(0, 300);
    } catch (e) { qe = ""; }
  }
  dbgOn = dev.startsWith("diag-");
  const data = await context(qe ? qe + " | " + q : q, hint, info, x, prevQ);
  if (qe) data["question in English"] = qe;
  const hist = [];
  const news = (data._news || []).slice(0, 8).filter(n => /^https?:\/\//.test(n.u || "")).map(n => ({ t: n.t, s: n.s, u: n.u, ts: n.ts })); delete data._news;
  const lang = /[\u0C00-\u0C7F]/.test(q) ? "Telugu (Telugu script)" : /\b(cheppu|enti|emiti|ela|undi|chesthe|kavali|ante|gurinchi)\b/i.test(q) ? "simple English with a few Telugu words in English letters" : "simple English";
  const messages = [{ role: "system", content: SYSTEM + `\n- Reply in ${lang}.` }, ...hist, { role: "user", content: `DATA:\n${JSON.stringify(data, null, 1)}\n\n${prevQ.length ? "EARLIER QUESTIONS (context only): " + prevQ.join(" | ") + "\n\n" : ""}QUESTION: ${q}\n(Answer in ${lang}.)` }];
  // Telugu script takes several times more tokens than English: without room the answer is cut in the middle
  const long = lang.startsWith("Telugu") ? 1800 : 800;
  // Streaming (words appear as they are written, like a chat app): Workers AI sends server-sent events
  if (b.stream) {
    for (const m of MODELS) {
      try {
        const st = await env.AI.run(m, { messages, max_tokens: long, temperature: 0.3, stream: true });
        if (st && typeof st.getReader === "function") {
          await Promise.all([env.PUSH.put(kd, String(nd + 1), { expirationTtl: 172800 }), env.PUSH.put(ka, String(na + 1), { expirationTtl: 172800 })]);
          // the headlines used go first, so the app can list them with links under the answer
          const pipe = new TransformStream({ start(c) { if (news.length) c.enqueue(new TextEncoder().encode(`data: ${JSON.stringify({ news })}\n\n`)); } });
          return [new Response(st.pipeThrough(pipe), { headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-store", "X-Left": String(PER_DEVICE - nd - 1) } }), 200];
        }
      } catch (e) { /* next model */ }
    }
  }
  let ans = "", used = "";
  for (const m of MODELS) {
    try { const r = await env.AI.run(m, { messages, max_tokens: long, temperature: 0.3 }); ans = String((r && (r.response || r.result?.response)) || "").trim(); if (ans) { used = m; break; } }
    catch (e) { /* try the next model */ }
  }
  if (!ans) return [{ error: "Arth couldn't answer right now. Please try again in a minute." }, 502];
  await Promise.all([env.PUSH.put(kd, String(nd + 1), { expirationTtl: 172800 }), env.PUSH.put(ka, String(na + 1), { expirationTtl: 172800 })]);
  return [{ a: ans.slice(0, 4000), news, left: PER_DEVICE - nd - 1, m: used.split("/").pop(), stocks: (data.stocks || []).map(s => s.symbol), t: data.prices_as_of, ...(dev.startsWith("diag-") ? { dbg: (data.stocks || []).map(s => [s.name, s["news about it (last 7 days)"]]), ms: Date.now() - T0 } : {}) }, 200];
}
