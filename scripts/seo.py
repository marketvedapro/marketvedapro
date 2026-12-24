"""Search-engine pages for MarketVedaPro, built from data/live.json after each data refresh.

The app itself is one page whose sections live behind '#' links, which search engines don't index
as separate pages. These small static pages carry the same real figures as plain HTML, each with
its own title, description and structured data, and link into the live app.

  ipo/index.html                 all current IPOs
  ipo/<slug>/index.html          one page per IPO
  gold-rate-today/index.html     24K, 22K and silver
  share-market-today/index.html  Nifty, Sensex, top gainers and losers
  stock/<SYM>/index.html         the largest companies (rebuilt after the close only)
  sitemap.xml
"""
import urllib.parse
import datetime as dt
import html
import json
import os
import re

SITE = 'https://marketvedapro.com'
D = json.load(open('data/live.json'))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)
TODAY = NOW.strftime('%d %b %Y')
E = html.escape
PAGES = []  # (path, lastmod, priority)


def ind(v, d=0):
    """Indian digit grouping: 1,04,688.50"""
    v = round(float(v), d)
    neg, v = v < 0, abs(v)
    whole, frac = (('%.' + str(d) + 'f') % v).split('.') if d else (str(int(round(v))), '')
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        head = ','.join([head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1])
        whole = head + ',' + tail
    return ('-' if neg else '') + whole + ('.' + frac if frac else '')


def inr(v, d=0):
    try:
        return '₹' + ind(v, d)
    except Exception:
        return '–'


def page(path, title, desc, body, ld=None, prio='0.7'):
    url = f'{SITE}/{path}'
    lds = ''.join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in (ld or []))
    doc = f'''<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}"><meta name="robots" content="index,follow">
<meta property="og:type" content="website"><meta property="og:site_name" content="MarketVedaPro">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/icons/icon-512.png"><meta name="twitter:card" content="summary">
<meta name="theme-color" content="#0c0d10"><link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" sizes="96x96" href="/icons/favicon-96.png"><link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png"><link rel="apple-touch-icon" href="/icons/apple-touch-icon.png?v=5">
<link rel="manifest" href="/manifest.webmanifest">{lds}
<style>body{{margin:0;background:#0c0d10;color:#f2efe6;font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}main{{max-width:760px;margin:0 auto;padding:18px 16px 60px}}
a{{color:#a99bff}}header{{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid #222}}header img{{width:34px;height:34px;border-radius:9px}}header b{{font-size:18px}}
h1{{font-size:26px;line-height:1.25;margin:18px 0 6px}}h2{{font-size:19px;margin:26px 0 8px}}.mut{{color:#a3a19a;font-size:14px}}
table{{width:100%;border-collapse:collapse;font-size:15px}}td,th{{padding:9px 6px;border-bottom:1px solid #22252c;text-align:left}}th{{color:#a3a19a;font-weight:500}}td.r,th.r{{text-align:right}}
.up{{color:#3fd08f}}.dn{{color:#ff6f7d}}.cta{{display:inline-block;margin:16px 0;padding:12px 18px;border-radius:12px;background:#a99bff;color:#0c0d10;font-weight:700;text-decoration:none}}
nav.links a{{display:inline-block;margin:0 12px 8px 0}}footer{{margin-top:36px;font-size:13px;color:#a3a19a}}</style></head><body>
<header><a href="/"><img src="/icons/icon-192.png?v=5" alt="MarketVedaPro"></a><b>MarketVedaPro</b></header><main>{body}
<nav class="links"><h2>More on MarketVedaPro</h2><a href="/share-market-today/">Share market today</a><a href="/ipo/">IPOs</a><a href="/gold-rate-today/">Gold rate today</a><a href="/">Open the app</a></nav>
<footer>Prices from NSE and public sources, for study and information only. MarketVedaPro does not tell you to buy or sell. <a href="/#terms">Terms</a></footer></main></body></html>'''
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    out = path + ('index.html' if path.endswith('/') else '')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    old = open(out).read() if os.path.exists(out) else None
    if old != doc:
        open(out, 'w').write(doc)
    PAGES.append((path, prio))


def crumbs(*items):
    return {'@context': 'https://schema.org', '@type': 'BreadcrumbList', 'itemListElement': [
        {'@type': 'ListItem', 'position': k + 1, 'name': n, 'item': f'{SITE}/{p}'} for k, (n, p) in enumerate(items)]}


# ---------- IPOs ----------
ST = {'open': 'Open now', 'upcoming': 'Upcoming', 'closed': 'Closed', 'allot': 'Allotment out', 'listed': 'Listed'}
ipos = [i for i in D.get('ipos') or [] if i.get('slug') and i.get('n')]


def ipo_name(i):
    return re.sub(r'\s+(Limited|Ltd\.?)$', '', i['n'])


rows = ''.join(f'<tr><td><a href="/ipo/{E(i["slug"])}/">{E(ipo_name(i))}</a><br><span class="mut">{E(i.get("seg") or i.get("t") or "")}</span></td>'
               f'<td>{E(ST.get(i.get("st"), i.get("st") or ""))}</td><td>{E(i.get("open") or "–")} – {E(i.get("close") or "–")}</td><td class="r">{E(i.get("pr") or "–")}</td></tr>'
               for i in ipos)
page('ipo/', f'IPO today: open, upcoming IPOs, allotment status and listing ({NOW:%B %Y}) | MarketVedaPro',
     f'All current mainboard and SME IPOs on NSE and BSE: price band, dates, lot size, subscription, IPO Buzz, allotment status and listing price. Updated {TODAY}.',
     f'<h1>IPOs today: open, upcoming, allotment and listing</h1><p class="mut">Updated {TODAY} · {len(ipos)} IPOs</p>'
     f'<p>Every current IPO on NSE and BSE with its price band, dates and status. Open an IPO for lot size, subscription by category, allotment date and registrar. In the app you can check allotment for your whole family\'s PANs in one tap.</p>'
     f'<a class="cta" href="/#ipos">Open live IPOs in the app</a><table><tr><th>IPO</th><th>Status</th><th>Dates</th><th class="r">Price</th></tr>{rows}</table>',
     [crumbs(('Home', ''), ('IPOs', 'ipo/')),
      {'@context': 'https://schema.org', '@type': 'ItemList', 'itemListElement': [
          {'@type': 'ListItem', 'position': k + 1, 'url': f'{SITE}/ipo/{i["slug"]}/', 'name': ipo_name(i) + ' IPO'} for k, i in enumerate(ipos)]}], '0.9')

for i in ipos:
    nm = ipo_name(i)
    lot = i.get('lot')
    hi = None
    m = re.findall(r'[\d.]+', (i.get('pr') or '').replace(',', ''))
    if m:
        hi = float(m[-1])
    facts = [('Status', ST.get(i.get('st'), i.get('st'))), ('Exchange', i.get('ex') or i.get('seg')), ('Price band', i.get('pr')),
             ('Lot size', f'{lot} shares' if lot else None), ('Minimum investment', inr(hi * lot) if hi and lot else None),
             ('Issue size', f'₹{ind(i["size"], 2)} Cr' if i.get('size') else None), ('Fresh issue', f'₹{ind(i["fresh"], 2)} Cr' if i.get('fresh') else None),
             ('Offer for sale', f'₹{ind(i["ofs"], 2)} Cr' if i.get('ofs') else None), ('Face value', inr(i['fv'], 2) if i.get('fv') else None),
             ('Opens', i.get('open')), ('Closes', i.get('close')), ('Allotment', i.get('allot')), ('Refunds', i.get('refund')),
             ('Shares in demat', i.get('demat')), ('Listing', i.get('list')), ('Listing price', inr(i['lp'], 2) if i.get('lp') else None),
             ('Subscription (overall)', f'{i["sub"]:.2f}×' if i.get('sub') else None),
             ('IPO Buzz (unofficial)', f'₹{i["gmp"]:g} a share' if i.get('gmp') is not None else None),
             ('Registrar', i.get('reg')), ('Lead managers', i.get('lm')), ('Issue type', i.get('itype'))]
    tb = ''.join(f'<tr><th>{E(k)}</th><td>{E(str(v))}</td></tr>' for k, v in facts if v)
    cat = i.get('cat') or {}
    CN = {'q': 'QIB', 'n': 'NII (HNI)', 'b': 'Big NII', 's': 'Small NII', 'r': 'Retail', 'e': 'Employees', 't': 'Total'}
    ct = ''.join(f'<tr><td>{CN.get(k, k)}</td><td class="r">{v:.2f}×</td></tr>' for k, v in cat.items() if isinstance(v, (int, float)))
    st = ST.get(i.get('st'), '')
    desc = (f'{nm} IPO: price band {i.get("pr") or "TBA"}, lot {lot or "–"} shares, opens {i.get("open") or "TBA"}, closes {i.get("close") or "TBA"}, '
            f'allotment {i.get("allot") or "TBA"}, listing {i.get("list") or "TBA"}. Subscription, allotment status and listing price.')
    page(f'ipo/{i["slug"]}/', f'{nm} IPO: price, dates, lot size, subscription, allotment status | MarketVedaPro', desc,
         f'<p class="mut"><a href="/ipo/">IPOs</a> › {E(nm)}</p><h1>{E(nm)} IPO</h1><p class="mut">{E(st)} · updated {TODAY}</p>'
         f'<p>{E(desc)}</p><a class="cta" href="/#ipos">Check allotment for your family in the app</a>'
         f'<h2>IPO details</h2><table>{tb}</table>' + (f'<h2>Subscription by category</h2><table>{ct}</table>' if ct else '') +
         ('<p class="mut">IPO Buzz is unofficial grey-market talk, not regulated by SEBI, NSE or BSE. Use it only as a rough mood indicator.</p>' if i.get('gmp') is not None else '') +
         (f'<p><a href="{E(i["rhp"])}" rel="nofollow">Red herring prospectus (NSE)</a></p>' if i.get('rhp') else ''),
         [crumbs(('Home', ''), ('IPOs', 'ipo/'), (nm, f'ipo/{i["slug"]}/'))], '0.8')

# ---------- gold ----------
g = D.get('gold') or {}
if g.get('g24'):
    # same approximate shop rate as the app (shopEst in index.html): bullion before GST + usual shop margin
    g24, sv = g['g24'] / 10 / 1.03 * 1.015, (g.get('s') or 0) / 1.03 * 1.08
    g22 = g24 * 916 / 999
    tb = ''.join(f'<tr><td>{k}</td><td class="r">{inr(v)}</td><td class="r">{inr(v * 8)}</td><td class="r">{inr(v * 10)}</td></tr>' for k, v in (('24K (999)', g24), ('22K (916)', g22)))
    page('gold-rate-today/', f'Gold rate today in India: 24K and 22K per gram, silver per kg ({TODAY}) | MarketVedaPro',
         f'Gold rate today {TODAY}: 24K about {inr(g24)} per gram, 22K about {inr(g22)} per gram, 10 g 24K about {inr(g24 * 10)}. Silver about {inr(sv)} per kg. Live rates in the MarketVedaPro app.',
         f'<h1>Gold rate today in India</h1><p class="mut">{TODAY} · approximate shop rate, before GST and making charges</p>'
         f'<table><tr><th>Gold</th><th class="r">1 g</th><th class="r">8 g</th><th class="r">10 g</th></tr>{tb}</table>'
         + (f'<h2>Silver rate today</h2><table><tr><td>Silver (999)</td><td class="r">{inr(sv / 1000, 2)} / g</td><td class="r">{inr(sv)} / kg</td></tr></table>' if sv else '') +
         '<p>24K (999) is pure gold, used for coins and bars. 22K (916) is jewellery gold. Jewellers add 3% GST and their own making charges on top. These rates are approximate, worked out from the live bullion rate plus the usual shop margin; your jeweller\'s rate can be a little different.</p>'
         '<a class="cta" href="/#gold">See live gold and silver rates</a>', [crumbs(('Home', ''), ('Gold rate today', 'gold-rate-today/'))], '0.9')

# ---------- market today ----------
ix = D.get('idx') or {}
st_all = [s for s in D.get('stocks') or [] if (s.get('mc') or 0) >= 500]
gain = sorted(st_all, key=lambda s: -s['p'])[:20]
lose = sorted(st_all, key=lambda s: s['p'])[:20]


def srow(s):
    # smaller shares have no page of their own: open them in the app instead of linking to a missing page
    href = f'/stock/{E(s["s"])}/' if os.path.isfile(f'stock/{s["s"]}/index.html') else f'/#stock-{E(s["s"])}'
    return f'<tr><td><a href="{href}">{E(s["n"])}</a></td><td class="r">{inr(s["c"], 2)}</td><td class="r {"up" if s["p"] >= 0 else "dn"}">{s["p"]:+.2f}%</td></tr>'


itb = ''.join(f'<tr><td>{k}</td><td class="r">{ind(v["c"], 2)}</td><td class="r {"up" if v["p"] >= 0 else "dn"}">{v["p"]:+.2f}%</td></tr>'
              for k, v in ix.items() if isinstance(v, dict) and v.get('c'))
n, sx = ix.get('NIFTY') or {}, ix.get('SENSEX') or {}
page('share-market-today/', f'Share market today: Nifty, Sensex, top gainers and losers ({TODAY}) | MarketVedaPro',
     f'Stock market today {TODAY}: Nifty {ind(n.get("c", 0), 2)} ({n.get("p", 0):+.2f}%), Sensex {ind(sx.get("c", 0), 2)} ({sx.get("p", 0):+.2f}%). Top NSE gainers and losers.',
     f'<h1>Share market today</h1><p class="mut">{TODAY}</p><table><tr><th>Index</th><th class="r">Level</th><th class="r">Change</th></tr>{itb}</table>'
     f'<h2>Top gainers</h2><table>{"".join(map(srow, gain))}</table><h2>Top losers</h2><table>{"".join(map(srow, lose))}</table>'
     '<a class="cta" href="/#today">Open live market in the app</a>', [crumbs(('Home', ''), ('Share market today', 'share-market-today/'))], '0.9')

# ---------- stocks: the largest companies, rebuilt once a day after the close ----------
after_close = NOW.weekday() < 5 and (NOW.hour, NOW.minute) >= (15, 45) or os.environ.get('SEO_STOCKS')
top = sorted([s for s in D.get('stocks') or [] if s.get('mc')], key=lambda s: -s['mc'])[:600]
fno = {f['s']: f for f in D.get('fno') or []}
for s in top:
    path = f'stock/{s["s"]}/'
    if not after_close and os.path.exists(path + 'index.html'):
        PAGES.append((path, '0.6'))
        continue
    f = fno.get(s['s'])
    facts = [('NSE symbol', s['s']), ('Price', inr(s['c'], 2)), ('Change', f'{s["p"]:+.2f}%'), ('Market cap', f'₹{ind(s["mc"])} Cr'),
             ('Face value', inr(s['fv'], 2) if s.get('fv') else None), ('F&O lot size', f'{f["lot"]} shares' if f and f.get('lot') else None),
             ('1 F&O lot', inr(f['lot'] * f['fp']) if f and f.get('lot') else None)]
    tb = ''.join(f'<tr><th>{k}</th><td>{E(str(v))}</td></tr>' for k, v in facts if v)
    page(path, f'{s["n"]} share price today ({s["s"]}) | MarketVedaPro',
         f'{s["n"]} ({s["s"]}) share price {inr(s["c"], 2)} ({s["p"]:+.2f}%) on {TODAY}. Market cap ₹{ind(s["mc"])} Cr. Live chart, fundamentals, events and F&O in MarketVedaPro.',
         f'<p class="mut"><a href="/share-market-today/">Market</a> › {E(s["s"])}</p><h1>{E(s["n"])} share price</h1><p class="mut">NSE: {E(s["s"])} · as of {TODAY}</p>'
         f'<table>{tb}</table><a class="cta" href="/#stock-{E(s["s"])}">Live chart, fundamentals and events</a>',
         [crumbs(('Home', ''), ('Stocks', 'share-market-today/'), (s['n'], path))], '0.6')

# ---------- sitemap ----------
seen, urls = set(), [('', '1.0'), ('welcome.html', '0.5'), ('privacy/', '0.3')] + PAGES
xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
for p, pr in urls:
    if p in seen:
        continue
    seen.add(p)
    loc = E(SITE + '/' + urllib.parse.quote(p, safe='/'))  # M&M -> M%26M, then XML-escaped
    xml.append(f'  <url><loc>{loc}</loc><lastmod>{NOW:%Y-%m-%d}</lastmod><priority>{pr}</priority></url>')
xml.append('</urlset>')
open('sitemap.xml', 'w').write('\n'.join(xml) + '\n')
print('seo pages:', len(PAGES))
