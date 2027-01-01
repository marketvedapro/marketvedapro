"""Search-engine pages for MarketVedaPro, built from data/live.json after each data refresh.

The app itself is one page whose sections live behind '#' links, which search engines don't index
as separate pages. These small static pages carry the same real figures as plain HTML, each with
its own title, description and structured data, and link into the live app.

  ipo/index.html                 all current IPOs
  ipo/<slug>/index.html          one page per IPO
  gold-rate-today/index.html     24K, 22K and silver
  share-market-today/index.html  Nifty, Sensex, top gainers and losers
  stock/<SYM>/index.html         the largest companies (rebuilt after the close only)
  sector/<name>/, stocks/        companies by industry, and the full list (so every stock page is linked from somewhere)
  ipo-gmp-today/, ipo-allotment-status/, ipo-guide/, fno-lot-size/, top-gainers-today/, top-losers-today/,
  results-calendar/, dividend-dates/, nse-holidays-2027/, te/... (Telugu gold, IPO and market pages)
  sitemap.xml
"""
import urllib.parse
import datetime as dt
import html
import json
import os
import re
import subprocess

SITE = 'https://marketvedapro.com'
D = json.load(open('data/live.json'))
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)
TODAY = NOW.strftime('%d %b %Y')
E = html.escape
PAGES = []  # (path, priority)
CHANGED = set()  # pages whose content is new in this run: only these get today's date in the sitemap
OLDMOD = dict(re.findall(r'<loc>https://marketvedapro\.com/([^<]*)</loc><lastmod>([\d-]+)</lastmod>', open('sitemap.xml').read())) if os.path.exists('sitemap.xml') else {}
MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
NAV = [('share-market-today/', 'Share market today'), ('top-gainers-today/', 'Top gainers'), ('top-losers-today/', 'Top losers'), ('ipo/', 'IPOs'),
       ('ipo-gmp-today/', 'IPO GMP today'), ('ipo-allotment-status/', 'IPO allotment status'), ('ipo-guide/', 'IPO guide'), ('gold-rate-today/', 'Gold rate today'),
       ('fno-lot-size/', 'F&O lot sizes'), ('results-calendar/', 'Results dates'), ('dividend-dates/', 'Dividend dates'), ('nse-holidays-2027/', 'NSE holidays 2027'),
       ('stocks/', 'All stocks'), ('te/', 'తెలుగు')]


def faq(qa):
    """Questions and answers as visible text plus the same as structured data."""
    qa = [(q, a) for q, a in qa if a]
    if not qa:
        return '', None
    return ('<h2>Questions people ask</h2>' + ''.join(f'<h3>{E(q)}</h3><p>{E(a)}</p>' for q, a in qa),
            {'@context': 'https://schema.org', '@type': 'FAQPage', 'mainEntity': [
                {'@type': 'Question', 'name': q, 'acceptedAnswer': {'@type': 'Answer', 'text': a}} for q, a in qa]})


def slugify(x):
    return re.sub(r'[^a-z0-9]+', '-', str(x).lower().replace('&', ' and ')).strip('-')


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


def page(path, title, desc, body, ld=None, prio='0.7', lang='en', alt=None):
    url = f'{SITE}/{path}'
    lds = ''.join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>' for x in (ld or []) if x)
    alts = ''.join(f'<link rel="alternate" hreflang="{k}" href="{SITE}/{v}">' for k, v in (alt or {}).items())
    nav = ''.join(f'<a href="/{a}">{E(b)}</a>' for a, b in NAV if a != path)
    doc = f'''<!DOCTYPE html><html lang="{lang}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{E(title)}</title><meta name="description" content="{E(desc)}">
<link rel="canonical" href="{url}"><meta name="robots" content="index,follow,max-image-preview:large">{alts}
<meta property="og:type" content="website"><meta property="og:site_name" content="MarketVedaPro">
<meta property="og:title" content="{E(title)}"><meta property="og:description" content="{E(desc)}"><meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}/icons/og.png"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#0c0d10"><link rel="icon" href="/favicon.ico" sizes="48x48"><link rel="icon" type="image/png" sizes="96x96" href="/icons/favicon-96.png"><link rel="icon" type="image/png" sizes="192x192" href="/icons/icon-192.png"><link rel="apple-touch-icon" href="/icons/apple-touch-icon.png?v=5">
<link rel="manifest" href="/manifest.webmanifest">{lds}
<style>body{{margin:0;background:#0c0d10;color:#f2efe6;font:16px/1.6 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}}main{{max-width:760px;margin:0 auto;padding:18px 16px 60px}}
a{{color:#a99bff}}header{{display:flex;align-items:center;gap:10px;padding:12px 16px;border-bottom:1px solid #222}}header img{{width:34px;height:34px;border-radius:9px}}header b{{font-size:18px}}
h1{{font-size:26px;line-height:1.25;margin:18px 0 6px}}h2{{font-size:19px;margin:26px 0 8px}}h3{{font-size:16px;margin:16px 0 2px}}.mut{{color:#a3a19a;font-size:14px}}
table{{width:100%;border-collapse:collapse;font-size:15px}}td,th{{padding:9px 6px;border-bottom:1px solid #22252c;text-align:left}}th{{color:#a3a19a;font-weight:500}}td.r,th.r{{text-align:right}}
.up{{color:#3fd08f}}.dn{{color:#ff6f7d}}.cta{{display:inline-block;margin:16px 0;padding:12px 18px;border-radius:12px;background:#a99bff;color:#0c0d10;font-weight:700;text-decoration:none}}
nav.links a{{display:inline-block;margin:0 12px 8px 0}}footer{{margin-top:36px;font-size:13px;color:#a3a19a}}</style></head><body>
<header><a href="/"><img src="/icons/icon-192.png?v=5" alt="MarketVedaPro"></a><b>MarketVedaPro</b></header><main>{body}
<nav class="links"><h2>More on MarketVedaPro</h2>{nav}<a href="/">Open the app</a></nav>
<footer>Prices from NSE and public sources, for study and information only. MarketVedaPro does not tell you to buy or sell. <a href="/#terms">Terms</a></footer></main></body></html>'''
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    out = path + ('index.html' if path.endswith('/') else '')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    old = open(out).read() if os.path.exists(out) else None
    if old != doc:
        open(out, 'w').write(doc)
        CHANGED.add(path)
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
# IPOs that have dropped off the live list keep their page: link them, or search engines lose them
have, arch = {i['slug'] for i in ipos}, []
for d in sorted(os.listdir('ipo') if os.path.isdir('ipo') else []):
    if d in have or not os.path.isfile(f'ipo/{d}/index.html'):
        continue
    t = open(f'ipo/{d}/index.html').read()
    h = re.search(r'<h1>(.*?) IPO</h1>', t)
    if '<th>Status</th><td>Listed' not in t:
        # we stopped following it before it listed, so its "Open now" is out of date: keep it out of search
        if 'content="noindex' not in t:
            open(f'ipo/{d}/index.html', 'w').write(re.sub(r'content="index,follow[^"]*"', 'content="noindex,follow"', t).replace('<h1>', '<p><b>This page is no longer updated. Dates and status below may have changed.</b></p><h1>', 1))
        continue
    if h:
        lp = re.search(r'Listing price</th><td>([^<]+)', t); ld_ = re.search(r'Listing</th><td>([^<]+)', t)
        arch.append((d, h.group(1), ld_ and ld_.group(1), lp and lp.group(1)))
        PAGES.append((f'ipo/{d}/', '0.4'))
ARCH = ('<h2>Earlier IPOs</h2><table><tr><th>IPO</th><th>Listing</th><th class="r">Listing price</th></tr>' + ''.join(
    f'<tr><td><a href="/ipo/{E(d)}/">{n}</a></td><td>{l or "–"}</td><td class="r">{p or "–"}</td></tr>' for d, n, l, p in arch) + '</table>') if arch else ''
page('ipo/', f'IPO today: open, upcoming IPOs, allotment status and listing ({NOW:%B %Y}) | MarketVedaPro',
     f'All current mainboard and SME IPOs on NSE and BSE: price band, dates, lot size, subscription, IPO Buzz, allotment status and listing price. Updated {TODAY}.',
     f'<h1>IPOs today: open, upcoming, allotment and listing</h1><p class="mut">Updated {TODAY} · {len(ipos)} IPOs</p>'
     f'<p>Every current IPO on NSE and BSE with its price band, dates and status. Open an IPO for lot size, subscription by category, allotment date and registrar. In the app you can check allotment for your whole family\'s PANs in one tap.</p>'
     f'<a class="cta" href="/#ipos">Open live IPOs in the app</a><table><tr><th>IPO</th><th>Status</th><th>Dates</th><th class="r">Price</th></tr>{rows}</table>{ARCH}',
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
    facts = [('Status', ST.get(i.get('st'), i.get('st'))), ('Exchange', i.get('ex') or {'MAIN': 'NSE & BSE'}.get(i.get('seg'), i.get('seg'))), ('Price band', i.get('pr')),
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
    now_ = next((x for x in D.get('stocks') or [] if x['s'] == i.get('sym')), None)
    qh, ql = faq([
        (f'What is the {nm} IPO allotment date?', i.get('allot') and (f'The {nm} IPO allotment date is {i["allot"]}.' + (f' The registrar is {i["reg"]}.' if i.get('reg') else ''))),
        (f'What is the {nm} IPO listing date?', i.get('list') and (f'{nm} listed on {i["list"]}' + (f' at {inr(i["lp"], 2)}' if i.get('lp') else '') + '.' if i.get('st') == 'listed' else f'{nm} is expected to list on {i["list"]}.')),
        (f'What is the {nm} IPO price and lot size?', i.get('pr') and lot and f'The price band is {i["pr"]} and one lot is {lot} shares, so one lot costs about {inr(hi * lot)} at the upper price.'),
        (f'What is the {nm} IPO GMP?', i.get('gmp') is not None and i.get('st') != 'listed' and f'The last grey market premium heard was ₹{i["gmp"]:g} a share ({TODAY}). It is unofficial and changes often.'),
        (f'How many times was the {nm} IPO subscribed?', i.get('sub') and f'It was subscribed {i["sub"]:.2f} times overall' + (f', and {cat["r"]:.2f} times by retail investors' if isinstance(cat.get('r'), (int, float)) else '') + '.'),
        (f'What is the {nm} share price now?', now_ and f'{nm} traded at {inr(now_["c"], 2)} on {TODAY}.'),
        (f'How do I check the {nm} IPO allotment status?', i.get('reg') and f'Check it on the registrar\'s website ({i["reg"]}) with your PAN, or check your whole family\'s PANs together in the MarketVedaPro app.')])
    desc = (f'{nm} IPO: price band {i.get("pr") or "TBA"}, lot {lot or "–"} shares, opens {i.get("open") or "TBA"}, closes {i.get("close") or "TBA"}, '
            f'allotment {i.get("allot") or "TBA"}, listing {i.get("list") or "TBA"}. Subscription, allotment status and listing price.')
    page(f'ipo/{i["slug"]}/', f'{nm} IPO: allotment date, listing date, GMP, price, lot size | MarketVedaPro', desc,
         f'<p class="mut"><a href="/ipo/">IPOs</a> › {E(nm)}</p><h1>{E(nm)} IPO</h1><p class="mut">{E(st)} · updated {TODAY}</p>'
         f'<p>{E(desc)}</p><a class="cta" href="/#ipos">Check allotment for your family in the app</a>'
         f'<h2>IPO details</h2><table>{tb}</table>' + (f'<h2>Subscription by category</h2><table>{ct}</table>' if ct else '') +
         ('<p class="mut">IPO Buzz is unofficial grey-market talk, not regulated by SEBI, NSE or BSE. Use it only as a rough mood indicator.</p>' if i.get('gmp') is not None else '') +
         (f'<p><a href="{E(i["rhp"])}" rel="nofollow">Red herring prospectus (NSE)</a></p>' if i.get('rhp') else '') + qh,
         [ql, crumbs(('Home', ''), ('IPOs', 'ipo/'), (nm, f'ipo/{i["slug"]}/'))], '0.8')

# ---------- gold ----------
g = D.get('gold') or {}
if g.get('g24'):
    # same approximate shop rate as the app (shopEst in index.html): bullion before GST + usual shop margin
    g24, sv = g['g24'] / 10 / 1.03 * 1.015, (g.get('s') or 0) / 1.03 * 1.08
    g22 = g24 * 916 / 999
    if g.get('day'):  # the day's rate, fixed once at about 10 AM
        g24, g22, sv = g['day']['g24'], g['day']['g22'], g['day'].get('s') or sv
    tb = ''.join(f'<tr><td>{k}</td><td class="r">{inr(v)}</td><td class="r">{inr(v * 8)}</td><td class="r">{inr(v * 10)}</td></tr>' for k, v in (('24K (999)', g24), ('22K (916)', g22)))
    page('gold-rate-today/', f'Gold rate today in India: 24K and 22K per gram, silver per kg ({TODAY}) | MarketVedaPro',
         f'Gold rate today {TODAY}: 24K about {inr(g24)} per gram, 22K about {inr(g22)} per gram, 10 g 24K about {inr(g24 * 10)}. Silver about {inr(sv)} per kg. Live rates in the MarketVedaPro app.',
         f'<h1>Gold rate today in India</h1><p class="mut">{TODAY} · approximate shop rate, before GST and making charges</p>'
         f'<table><tr><th>Gold</th><th class="r">1 g</th><th class="r">8 g</th><th class="r">10 g</th></tr>{tb}</table>'
         + (f'<h2>Silver rate today</h2><table><tr><td>Silver (999)</td><td class="r">{inr(sv / 1000, 2)} / g</td><td class="r">{inr(sv)} / kg</td></tr></table>' if sv else '') +
         '<p>24K (999) is pure gold, used for coins and bars. 22K (916) is jewellery gold. Jewellers add 3% GST and their own making charges on top. These rates are approximate, fixed once a day at about 10 AM from the bullion rate plus the usual shop margin; your jeweller\'s rate can be a little different.</p>'
         '<a class="cta" href="/#gold">See live gold and silver rates</a>', [crumbs(('Home', ''), ('Gold rate today', 'gold-rate-today/'))], '0.9', alt={'en-IN': 'gold-rate-today/', 'te-IN': 'te/gold-rate-today/'})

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
     '<a class="cta" href="/#today">Open live market in the app</a>', [crumbs(('Home', ''), ('Share market today', 'share-market-today/'))], '0.9', alt={'en-IN': 'share-market-today/', 'te-IN': 'te/share-market-today/'})

# ---------- lists people search for ----------
EV = []
try:
    EV = json.load(open('data/events.json')).get('e') or []
except Exception as x:
    print('events', x)
SN = {s['s']: s for s in D.get('stocks') or []}


def slink(sym):
    s = SN.get(sym)
    return f'<a href="{"/stock/" + E(sym) + "/" if os.path.isfile(f"stock/{sym}/index.html") else "/#stock-" + E(sym)}">{E(s["n"] if s else sym)}</a>'


for path, L, w, up in (('top-gainers-today/', gain, 'gainers', 1), ('top-losers-today/', lose, 'losers', 0)):
    big = sorted([s for s in D.get('stocks') or [] if (s.get('mc') or 0) >= 20000], key=lambda s: -s['p'] if up else s['p'])[:20]
    L = [s for s in L if (s['p'] > 0) == bool(up)]
    big = [s for s in big if (s['p'] > 0) == bool(up)]
    if not L:
        if os.path.isfile(path + 'index.html'):
            PAGES.append((path, '0.8'))
        continue
    page(path, f'Top {w} today on NSE ({TODAY}): stocks that {"rose" if up else "fell"} the most | MarketVedaPro',
         f'NSE top {w} on {TODAY}: ' + ', '.join(f'{re.sub(r" (Limited|Ltd.?)$", "", s["n"])} {s["p"]:+.1f}%' for s in L[:4]) + '. Price, change and links to each share.',
         f'<h1>Top {w} on NSE today</h1><p class="mut">{TODAY} · companies above ₹500 Cr market cap, biggest move first</p>'
         f'<table><tr><th>Share</th><th class="r">Price</th><th class="r">Change</th></tr>{"".join(map(srow, L))}</table>'
         f'<h2>Large companies that {"rose" if up else "fell"} the most</h2><p class="mut">Market cap ₹20,000 Cr and above</p><table>{"".join(map(srow, big))}</table>'
         '<p>A big one-day move is not a reason to buy or sell on its own. Look for the cause first: results, an order, a court ruling, a bonus or split, or a rumour.</p>'
         '<a class="cta" href="/#stocks">See live movers in the app</a>', [crumbs(('Home', ''), ('Share market today', 'share-market-today/'), (f'Top {w}', path))], '0.8')

live = [i for i in ipos if i.get('st') != 'listed']
gm = sorted([i for i in ipos if i.get('gmp') is not None and i.get('st') != 'listed'], key=lambda i: -(i['gmp'] or 0))


def hi_(i):
    m = re.findall(r'[\d.]+', (i.get('pr') or '').replace(',', ''))
    return float(m[-1]) if m else None


tb = ''.join(f'<tr><td><a href="/ipo/{E(i["slug"])}/">{E(ipo_name(i))}</a></td><td>{E(i.get("pr") or "–")}</td><td class="r">₹{i["gmp"]:g}</td><td class="r">{f"{i["gmp"] / hi_(i) * 100:+.1f}%" if hi_(i) else "–"}</td><td>{E(i.get("list") or "–")}</td></tr>' for i in gm)
done = [i for i in ipos if i.get('st') == 'listed' and i.get('lp') and hi_(i)]
dt_ = ''.join(f'<tr><td><a href="/ipo/{E(i["slug"])}/">{E(ipo_name(i))}</a></td><td class="r">{inr(hi_(i))}</td><td class="r">{inr(i["lp"], 2)}</td><td class="r {"up" if i["lp"] >= hi_(i) else "dn"}">{(i["lp"] / hi_(i) - 1) * 100:+.1f}%</td></tr>' for i in done)
qh, ql = faq([('What is IPO GMP?', 'GMP, or grey market premium, is the extra amount people informally offer for an IPO share before it lists. NSE, BSE and SEBI do not publish or regulate it.'),
              ('Does a high GMP mean a listing gain?', 'No. It is only a mood indicator, changes by the hour and often falls by listing day. Compare past GMP with the real listing prices in the table above.')])
page('ipo-gmp-today/', f'IPO GMP today ({TODAY}): grey market premium of open and upcoming IPOs | MarketVedaPro',
     f'IPO GMP today {TODAY}: ' + (', '.join(f'{ipo_name(i)} ₹{i["gmp"]:g}' for i in gm[:4]) or 'no open IPO has a premium right now') + '. With price band, expected listing date and real listing prices of recent IPOs.',
     f'<h1>IPO GMP today</h1><p class="mut">Updated {TODAY} · unofficial figures</p>'
     + (f'<table><tr><th>IPO</th><th>Price band</th><th class="r">GMP</th><th class="r">Over price</th><th>Listing</th></tr>{tb}</table>' if tb else '<p>No open or upcoming IPO has a grey market premium right now.</p>')
     + (f'<h2>Recent IPOs: real listing price</h2><table><tr><th>IPO</th><th class="r">Issue price</th><th class="r">Listed at</th><th class="r">Gain</th></tr>{dt_}</table>' if dt_ else '') + qh
     + '<a class="cta" href="/#ipos">See live IPOs in the app</a>', [ql, crumbs(('Home', ''), ('IPOs', 'ipo/'), ('IPO GMP today', 'ipo-gmp-today/'))], '0.9')

tb = ''.join(f'<tr><td><a href="/ipo/{E(i["slug"])}/">{E(ipo_name(i))}</a></td><td>{E(i.get("allot") or "–")}</td><td>{E(i.get("list") or "–")}</td><td>{E(re.sub(r" (Private )?(Limited|Ltd.?)$", "", i.get("reg") or "–"))}</td></tr>' for i in live + [i for i in ipos if i.get('st') == 'listed'])
qh, ql = faq([('When does IPO allotment come out?', 'Usually one working day after a share IPO closes, often late in the evening. Shares reach demat accounts a day later and list on the third working day. InvITs and REITs take longer.'),
              ('What do I need to check IPO allotment?', 'Your PAN is enough on most registrar websites. An application number or demat account number also works.'),
              ('Why does it say no record found?', 'The registrar may not have loaded that IPO yet, or the PAN did not apply in it. Try again after a few hours.'),
              ('Can I check allotment for my whole family?', 'Yes. In the MarketVedaPro app you can add your family\'s PANs once and check them together. The PANs stay on your phone.')])
page('ipo-allotment-status/', f'IPO allotment status: how to check, dates and registrar ({NOW:%B %Y}) | MarketVedaPro',
     f'Check IPO allotment status by PAN. Allotment date, listing date and registrar of every current IPO, updated {TODAY}, with simple steps.',
     f'<h1>IPO allotment status</h1><p class="mut">Updated {TODAY}</p><table><tr><th>IPO</th><th>Allotment</th><th>Listing</th><th>Registrar</th></tr>{tb}</table>'
     '<h2>How to check IPO allotment status</h2><ol><li>Find the registrar of your IPO in the table above.</li><li>Open the registrar\'s allotment page, or the Allotment section in MarketVedaPro.</li><li>Choose the IPO and enter your PAN.</li><li>You will see the number of shares allotted, or that none were.</li></ol>'
     '<p>If you got no shares, the money blocked in your bank account is released, normally by the next working day after allotment.</p><a class="cta" href="/#allot">Check allotment for your family</a>' + qh,
     [ql, crumbs(('Home', ''), ('IPOs', 'ipo/'), ('IPO allotment status', 'ipo-allotment-status/'))], '0.9')

G = [('How IPO allotment works', ['In a mainboard IPO, at least 35% of the shares are usually kept for retail investors, who can bid up to ₹2 lakh. If they ask for more shares than there are, a computer draw decides.', 'Every valid retail application has the same chance of one lot, however many lots it asked for. That is why families apply from several PANs instead of asking for more lots from one.']),
     ('IPO timeline: T+3', ['Shares list three working days after the issue closes. The day after closing the allotment is decided, the next day refunds start and shares reach demat accounts, and on the third day trading begins.', 'Retail bids count only if the UPI mandate is approved by the time given on the closing day.']),
     ('Mainboard and SME IPOs', ['Mainboard IPOs are larger companies on the main NSE and BSE platforms.', 'SME IPOs list on NSE Emerge or BSE SME. The smallest application is two lots, often above ₹2 lakh, and the shares can be hard to sell quickly because they trade in big lots.']),
     ('Paying: UPI or ASBA', ['With UPI you bid in your broker app and approve a request in your UPI app. With ASBA you apply from your bank\'s net banking.', 'Either way the money stays in your account, blocked, and leaves it only if you get shares.']),
     ('Reading subscription numbers', ['10 times means investors asked for ten times the shares on offer. Large institutions often bid on the last day, so first-day numbers can look weak.', 'For a retail investor the retail figure matters most: the higher it is, the smaller the chance of getting a lot.']),
     ('Grey market premium (GMP)', ['GMP is the unofficial extra price people talk about before listing. It is not regulated and often changes. Treat it as mood, not as a forecast.'])]
page('ipo-guide/', 'IPO guide for beginners: apply, allotment, T+3 timeline, GMP, SME IPOs | MarketVedaPro',
     'How IPOs work in India in simple words: applying with UPI or ASBA, how allotment is decided, the T+3 timeline, subscription numbers, GMP and SME IPOs.',
     '<h1>IPO guide for beginners</h1><p>How a company\'s first share sale works in India, from applying to listing day.</p>' + ''.join(f'<h2>{E(a)}</h2>' + ''.join(f'<p>{E(x)}</p>' for x in b) for a, b in G)
     + '<p><a href="/ipo/">See current IPOs</a> · <a href="/ipo-allotment-status/">Check allotment status</a></p>', [crumbs(('Home', ''), ('IPOs', 'ipo/'), ('IPO guide', 'ipo-guide/'))], '0.7')

fl = sorted([f for f in D.get('fno') or [] if f.get('lot')], key=lambda f: (SN.get(f['s'], {}).get('n') or f['s']).lower())
if fl:
    IXN = {'NIFTY': 'Nifty 50', 'BANKNIFTY': 'Bank Nifty', 'FINNIFTY': 'Fin Nifty', 'MIDCPNIFTY': 'Midcap Nifty', 'NIFTYNXT50': 'Nifty Next 50'}
    il = D.get('ixlot') or {}
    it = ''.join(f'<tr><td>{IXN[k]}</td><td class="r">{v}</td></tr>' for k, v in il.items() if k in IXN)
    tb = ''.join(f'<tr><td>{slink(f["s"])}<br><span class="mut">{E(f["s"])}</span></td><td class="r">{ind(f["lot"])}</td><td class="r">{inr(f["lot"] * (f.get("fp") or f["c"]))}</td></tr>' for f in fl)
    qh, ql = faq([('What is the Nifty lot size?', il.get('NIFTY') and f'One Nifty 50 lot is {il["NIFTY"]} units.'), ('What is the Bank Nifty lot size?', il.get('BANKNIFTY') and f'One Bank Nifty lot is {il["BANKNIFTY"]} units.'),
                  ('What does one lot cost?', 'Buying an option costs its price times the lot size. A futures contract needs a margin, often around 15% to 30% of the contract value, which your broker shows before you trade.')])
    page('fno-lot-size/', f'F&O lot size list {NOW:%B %Y}: Nifty, Bank Nifty and all {len(fl)} NSE stocks | MarketVedaPro',
         f'NSE F&O lot sizes, updated {TODAY}: Nifty {il.get("NIFTY", "–")}, Bank Nifty {il.get("BANKNIFTY", "–")} and all {len(fl)} F&O stocks, with the contract value of one lot.',
         f'<h1>F&O lot size list</h1><p class="mut">Updated {TODAY} · from NSE</p><h2>Index lot sizes</h2><table>{it}</table><h2>Stock lot sizes</h2><table><tr><th>Stock</th><th class="r">Lot size</th><th class="r">Value of 1 lot</th></tr>{tb}</table>'
         f'<p>9 out of 10 individual F&O traders lose money, according to a SEBI study.</p>{qh}<a class="cta" href="/#fno">Open the live option chain</a>', [ql, crumbs(('Home', ''), ('F&O lot size', 'fno-lot-size/'))], '0.8')


def dmy(x):
    d = dt.date.fromisoformat(x)
    return f'{d.day} {MON[d.month - 1]}'


t0 = NOW.date().isoformat()
res = sorted({(e[1], e[2]) for e in EV if e[0] == 'm' and e[1] >= t0 and 'result' in (str(e[3]) + str(e[4])).lower() and e[2] in SN}, key=lambda x: (x[0], -(SN[x[1]].get('mc') or 0)))
if res:
    big = [SN[x[1]]['n'] for x in sorted(res, key=lambda x: -(SN[x[1]].get('mc') or 0))[:3]]
    tb = ''.join(f'<tr><td>{dmy(d)}</td><td>{slink(s)}</td><td class="r">{inr(SN[s]["c"], 2)}</td></tr>' for d, s in res[:300])
    page('results-calendar/', f'Quarterly results dates {NOW:%B %Y}: which companies report and when | MarketVedaPro',
         f'Upcoming quarterly results dates of {len(res)} NSE companies, including {", ".join(big)}. From board meeting notices, updated {TODAY}.',
         f'<h1>Quarterly results calendar</h1><p class="mut">Updated {TODAY} · from board meeting notices sent to NSE</p><table><tr><th>Date</th><th>Company</th><th class="r">Price</th></tr>{tb}</table><a class="cta" href="/#events">See all events in the app</a>',
         [crumbs(('Home', ''), ('Results calendar', 'results-calendar/'))], '0.8')
elif os.path.isfile('results-calendar/index.html'):
    PAGES.append(('results-calendar/', '0.8'))
dv = sorted({(e[1], e[2], str(e[3])) for e in EV if e[0] == 'a' and e[1] >= t0 and re.search('dividend|bonus|split', str(e[3]), re.I) and e[2] in SN})
if dv:
    tb = ''.join(f'<tr><td>{dmy(d)}</td><td>{slink(s)}</td><td>{E(w)}</td></tr>' for d, s, w in dv[:300])
    page('dividend-dates/', f'Dividend, bonus and split dates {NOW:%B %Y}: ex-dates of NSE stocks | MarketVedaPro',
         f'Upcoming ex-dates for dividends, bonus shares and stock splits of {len({s for _, s, _ in dv})} NSE companies, updated {TODAY}.',
         f'<h1>Dividend, bonus and split dates</h1><p class="mut">Updated {TODAY} · from NSE corporate actions</p><p>To get a dividend or bonus you must own the share before its ex-date.</p><table><tr><th>Ex-date</th><th>Company</th><th>What</th></tr>{tb}</table>',
         [crumbs(('Home', ''), ('Dividend dates', 'dividend-dates/'))], '0.8')
elif os.path.isfile('dividend-dates/index.html'):
    PAGES.append(('dividend-dates/', '0.8'))

HOL = [('2027-01-26', 'Republic Day'), ('2027-03-10', 'Id-ul-Fitr (Ramzan Eid)'), ('2027-03-22', 'Holi'), ('2027-03-26', 'Good Friday'), ('2027-04-14', 'Dr. Babasaheb Ambedkar Jayanti'),
       ('2027-04-15', 'Shri Ram Navami'), ('2027-04-19', 'Shri Mahavir Jayanti'), ('2027-05-17', 'Bakri Id'), ('2027-06-16', 'Muharram'), ('2027-10-29', 'Diwali Laxmi Pujan (Muhurat trading)')]
if NOW.year <= 2027:
    nx = next(((d, h) for d, h in HOL if d >= t0), None)
    tb = ''.join(f'<tr><td>{dmy(d)} 2027</td><td>{dt.date.fromisoformat(d):%A}</td><td>{h}</td></tr>' for d, h in HOL)
    qh, ql = faq([('Which is the next NSE holiday?', nx and f'{nx[1]}, on {dt.date.fromisoformat(nx[0]):%A}, {dmy(nx[0])} 2027.'), ('When is Muhurat trading in 2027?', 'On Friday, 29 October 2027, the day of Diwali Laxmi Pujan. NSE announces the time closer to the date.'),
                  ('Is the share market open on Saturday and Sunday?', 'No. NSE and BSE trade Monday to Friday, 9:15 am to 3:30 pm, except for special sessions the exchanges announce.')])
    page('nse-holidays-2027/', 'NSE holidays 2027: share market holiday list with dates and days | MarketVedaPro',
         'All 10 weekday holidays of NSE and BSE in 2027 with dates and days, from Republic Day on 26 January to Diwali on 29 October, and Muhurat trading.',
         f'<h1>NSE and BSE holidays 2027</h1><p>The share market is shut on these 10 weekdays in 2027, besides Saturdays and Sundays.</p><table><tr><th>Date</th><th>Day</th><th>Holiday</th></tr>{tb}</table><p class="mut">From NSE circular NSE/CMTR/78111. NSE can change a date by a later circular.</p>{qh}',
         [ql, crumbs(('Home', ''), ('NSE holidays 2027', 'nse-holidays-2027/'))], '0.8')

# ---------- Telugu ----------
TM = ['జనవరి', 'ఫిబ్రవరి', 'మార్చి', 'ఏప్రిల్', 'మే', 'జూన్', 'జూలై', 'ఆగస్టు', 'సెప్టెంబర్', 'అక్టోబర్', 'నవంబర్', 'డిసెంబర్']
TT = f'{NOW.day} {TM[NOW.month - 1]} {NOW.year}'
if g.get('g24'):
    tb = ''.join(f'<tr><td>{k}</td><td class="r">{inr(v)}</td><td class="r">{inr(v * 8)}</td><td class="r">{inr(v * 10)}</td></tr>' for k, v in (('24 క్యారెట్', g24), ('22 క్యారెట్', g22)))
    page('te/gold-rate-today/', f'ఈరోజు బంగారం ధర ({TT}): 24, 22 క్యారెట్, వెండి ధర | MarketVedaPro',
         f'ఈరోజు బంగారం ధర {TT}: 24 క్యారెట్ 10 గ్రాములు సుమారు {inr(g24 * 10)}, 22 క్యారెట్ 10 గ్రాములు సుమారు {inr(g22 * 10)}. వెండి కిలో సుమారు {inr(sv)}.',
         f'<h1>ఈరోజు బంగారం ధర</h1><p class="mut">{TT} · సుమారు షాప్ ధర, GST మరియు తయారీ ఛార్జీలు కలపకుండా</p><table><tr><th>బంగారం</th><th class="r">1 గ్రాము</th><th class="r">8 గ్రాములు</th><th class="r">10 గ్రాములు</th></tr>{tb}</table>'
         f'<h2>ఈరోజు వెండి ధర</h2><p>వెండి గ్రాము సుమారు {inr(sv / 1000, 2)}, కిలో సుమారు {inr(sv)}.</p><h2>GST కలిపితే ఎంత?</h2><p>బంగారంపై 3% GST ఉంటుంది. 24 క్యారెట్ 10 గ్రాములు GST తో సుమారు {inr(g24 * 10.3)}, 22 క్యారెట్ సుమారు {inr(g22 * 10.3)}. నగలకు తయారీ ఛార్జీలు అదనం.</p>'
         '<p>ఇవి ఉదయం 10 గంటల సమయంలో బులియన్ ధర నుంచి రోజుకు ఒకసారి లెక్కించే అంచనాలు. మీ షాపులో ధర కొంచెం తేడాగా ఉండవచ్చు.</p><a class="cta" href="/#gold">లైవ్ ధరలు చూడండి</a>',
         [crumbs(('Home', ''), ('తెలుగు', 'te/'), ('బంగారం ధర', 'te/gold-rate-today/'))], '0.9', lang='te', alt={'en-IN': 'gold-rate-today/', 'te-IN': 'te/gold-rate-today/'})
STT = {'open': 'ఇప్పుడు ఓపెన్', 'upcoming': 'త్వరలో', 'closed': 'ముగిసింది', 'allot': 'అలాట్‌మెంట్ వచ్చింది', 'listed': 'లిస్ట్ అయింది'}
rows = ''.join(f'<tr><td><a href="/ipo/{E(i["slug"])}/">{E(ipo_name(i))}</a><br><span class="mut">{STT.get(i.get("st"), "")}</span></td><td>{E(i.get("open") or "–")} – {E(i.get("close") or "–")}</td><td>{E(i.get("allot") or "–")}</td><td>{E(i.get("list") or "–")}</td><td class="r">{E(i.get("pr") or "–")}</td></tr>' for i in ipos)
page('te/ipo/', f'ఈరోజు IPOలు ({TT}): తేదీలు, ధర, అలాట్‌మెంట్, లిస్టింగ్ | MarketVedaPro',
     f'ప్రస్తుత IPOల జాబితా: ఓపెన్, క్లోజ్, అలాట్‌మెంట్, లిస్టింగ్ తేదీలు మరియు ధరలు. {TT} న అప్‌డేట్ చేశాం.',
     f'<h1>ఈరోజు IPOలు</h1><p class="mut">{TT}</p><table><tr><th>IPO</th><th>తేదీలు</th><th>అలాట్‌మెంట్</th><th>లిస్టింగ్</th><th class="r">ధర</th></tr>{rows}</table>'
     '<h2>IPO అలాట్‌మెంట్ ఎలా చెక్ చేయాలి?</h2><p>IPO ముగిసిన తర్వాతి పని రోజున సాధారణంగా అలాట్‌మెంట్ వస్తుంది. రిజిస్ట్రార్ వెబ్‌సైట్‌లో మీ PAN నంబర్‌తో చూడవచ్చు. MarketVedaPro యాప్‌లో కుటుంబంలోని అందరి PANలు ఒకేసారి చెక్ చేయవచ్చు.</p>'
     '<h2>షేర్లు రాకపోతే డబ్బు ఏమవుతుంది?</h2><p>మీ బ్యాంక్ ఖాతాలో బ్లాక్ అయిన డబ్బు విడుదల అవుతుంది. షేర్లు వచ్చినప్పుడే డబ్బు కట్ అవుతుంది.</p><a class="cta" href="/#allot">అలాట్‌మెంట్ చెక్ చేయండి</a>',
     [crumbs(('Home', ''), ('తెలుగు', 'te/'), ('IPOలు', 'te/ipo/'))], '0.8', lang='te')
page('te/share-market-today/', f'ఈరోజు షేర్ మార్కెట్ ({TT}): నిఫ్టీ, సెన్సెక్స్, ఎక్కువ పెరిగిన షేర్లు | MarketVedaPro',
     f'ఈరోజు షేర్ మార్కెట్ {TT}: నిఫ్టీ {ind(n.get("c", 0), 2)} ({n.get("p", 0):+.2f}%), సెన్సెక్స్ {ind(sx.get("c", 0), 2)} ({sx.get("p", 0):+.2f}%). ఎక్కువ పెరిగిన, పడిన షేర్లు.',
     f'<h1>ఈరోజు షేర్ మార్కెట్</h1><p class="mut">{TT}</p><p>నిఫ్టీ {ind(n.get("c", 0), 2)} వద్ద ఉంది ({n.get("p", 0):+.2f}%). సెన్సెక్స్ {ind(sx.get("c", 0), 2)} వద్ద ఉంది ({sx.get("p", 0):+.2f}%).</p><h2>ఎక్కువ పెరిగిన షేర్లు</h2><table>{"".join(map(srow, gain[:10]))}</table><h2>ఎక్కువ పడిన షేర్లు</h2><table>{"".join(map(srow, lose[:10]))}</table>'
     '<p>ఇది సమాచారం మాత్రమే. కొనమని లేదా అమ్మమని సలహా కాదు.</p><a class="cta" href="/#today">లైవ్ మార్కెట్ చూడండి</a>',
     [crumbs(('Home', ''), ('తెలుగు', 'te/'), ('షేర్ మార్కెట్', 'te/share-market-today/'))], '0.8', lang='te', alt={'en-IN': 'share-market-today/', 'te-IN': 'te/share-market-today/'})
page('te/', 'MarketVedaPro తెలుగులో: షేర్ మార్కెట్, IPOలు, బంగారం ధర', 'షేర్ మార్కెట్, IPO తేదీలు, అలాట్‌మెంట్, ఈరోజు బంగారం, వెండి ధరలు తెలుగులో. ఉచితం.',
     '<h1>MarketVedaPro తెలుగులో</h1><p>భారత షేర్ మార్కెట్, IPOలు, బంగారం ధరలు సులభమైన తెలుగులో.</p><ul><li><a href="/te/gold-rate-today/">ఈరోజు బంగారం, వెండి ధర</a></li><li><a href="/te/share-market-today/">ఈరోజు షేర్ మార్కెట్</a></li><li><a href="/te/ipo/">ఈరోజు IPOలు, అలాట్‌మెంట్ తేదీలు</a></li></ul><p>యాప్‌లోని Ask Arth ని తెలుగులో ప్రశ్నలు అడగవచ్చు.</p>',
     [crumbs(('Home', ''), ('తెలుగు', 'te/'))], '0.7', lang='te')

# ---------- stocks: the largest companies, rebuilt once a day after the close ----------
after_close = NOW.weekday() < 5 and (NOW.hour, NOW.minute) >= (15, 45) or os.environ.get('SEO_STOCKS')
top = sorted([s for s in D.get('stocks') or [] if s.get('mc')], key=lambda s: -s['mc'])[:600]
fno = {f['s']: f for f in D.get('fno') or []}
HIST = os.environ.get('HIST_DIR') or '/tmp/seo-hist'
if after_close and not os.path.isdir(HIST + '/f'):
    # company figures live on the repo's "hist" branch
    try:
        subprocess.run(['git', 'clone', '-q', '--depth', '1', '--branch', 'hist', 'https://github.com/marketvedapro/marketvedapro', HIST], check=True, timeout=240)
    except Exception as x:
        print('::warning::seo: company figures not available', x)


def info(sym):
    try:
        return json.load(open(f'{HIST}/f/{sym}.json'))
    except Exception:
        return {}


def quarters(fin):
    """Quarterly rows without the year-to-date totals NSE files list for some old quarters (same rule as the app's finClean)."""
    q = [x for x in (fin or {}).get('qr') or [] if x[1] and x[1] > 0]
    if len(q) >= 4:
        def ok(x):
            o = sorted(y[1] for y in q if y is not x)
            return x[1] <= 1.5 * o[len(o) // 2] or x[0][5:7] not in ('09', '12')
        q = [x for x in q if ok(x)]
    pr = dict((x[0], x[1]) for x in (fin or {}).get('qp') or [])
    return [(d, r, pr.get(d)) for d, r in q][-6:]


try:
    IND = json.load(open(HIST + '/ind.json'))
except Exception:
    IND = {}
TOPS = {s['s'] for s in top}
i_of = {}
for k, v in IND.items():
    for x in v.get('s') or []:
        i_of.setdefault(x, k)
F = {}
if after_close:
    F = {s['s']: info(s['s']) for s in top}
groups = {}
for s in top:
    k = (F.get(s['s']) or {}).get('industry') or i_of.get(s['s'])
    if k:
        groups.setdefault(k, []).append(s)
groups = {k: v for k, v in groups.items() if len(v) >= 4}
secpath = {k: f'sector/{slugify(k)}/' for k in groups}
cr = lambda v: f'₹{ind(v / 1e7)} Cr'
for s in top:
    path = f'stock/{s["s"]}/'
    if not after_close and os.path.exists(path + 'index.html'):
        PAGES.append((path, '0.6'))
        continue
    f, I = fno.get(s['s']), F.get(s['s']) or {}
    nm = re.sub(r'\s+(Limited|Ltd\.?)$', '', s['n'])
    k = I.get('industry') or i_of.get(s['s'])
    hi52, lo52 = I.get('hi52'), I.get('lo52')
    hi52, lo52 = max(hi52, s['c']) if hi52 else None, min(lo52, s['c']) if lo52 else None
    pe = round(s['c'] / I['eps'], 1) if I.get('eps') and I['eps'] > 0 else None
    ipe = (IND.get(k) or {}).get('pe')
    facts = [('NSE symbol', s['s']), ('Price', inr(s['c'], 2)), ('Change', f'{s["p"]:+.2f}%'), ('Market cap', f'₹{ind(s["mc"])} Cr'),
             ('52-week high', inr(hi52, 2) if hi52 else None), ('52-week low', inr(lo52, 2) if lo52 else None),
             ('P/E', pe and f'{pe:g}' + (f' (industry {ipe:g})' if ipe else '')), ('P/B', I.get('pb') and f'{I["pb"]:g}'), ('EPS (12 months)', I.get('eps') and inr(I['eps'], 2)),
             ('ROE', I.get('roe') and f'{I["roe"]:g}%'), ('Dividend yield', I.get('dy') and f'{I["dy"]:g}%'),
             ('Face value', inr(s['fv'], 2) if s.get('fv') else None), ('F&O lot size', f'{f["lot"]} shares' if f and f.get('lot') else None),
             ('1 F&O lot', inr(f['lot'] * f['fp']) if f and f.get('lot') else None)]
    tb = ''.join(f'<tr><th>{E(a)}</th><td>{E(str(v))}</td></tr>' for a, v in facts if v)
    say = f'{nm} trades on the NSE as {s["s"]}' + (f' in the {k} industry' if k else '') + f'. On {TODAY} the share was at {inr(s["c"], 2)}, {"up" if s["p"] >= 0 else "down"} {abs(s["p"]):.2f}% on the day.'
    if hi52 and lo52:
        say += f' That is {max(0, (1 - s["c"] / hi52) * 100):.0f}% below its 52-week high and {max(0, (s["c"] / lo52 - 1) * 100):.0f}% above its 52-week low.'
    if pe and ipe:
        say += f' It trades at {pe:g} times its yearly earnings, against {ipe:g} for its industry.'
    Q = quarters(I.get('fin'))
    ql_ = lambda d: f'{MON[int(d[5:7]) - 1]} {d[:4]}'
    qt = ''
    if len(Q) >= 3:
        qt = '<h2>Quarterly results</h2><table><tr><th>Quarter ended</th><th class="r">Revenue</th><th class="r">Net profit</th></tr>' + ''.join(
            f'<tr><td>{ql_(d)}</td><td class="r">{cr(a)}</td><td class="r">{cr(b) if b is not None else "–"}</td></tr>' for d, a, b in reversed(Q)) + '</table>'
        a, b = Q[-2], Q[-1]
        qt += f'<p>Revenue in the quarter ended {ql_(b[0])} was {cr(b[1])}, {"up" if b[1] >= a[1] else "down"} {abs(b[1] / a[1] - 1) * 100:.1f}% from the quarter ended {ql_(a[0])}.</p>'
    hold = ''
    if I.get('ins') is not None and I.get('inst') is not None and I['ins'] + I['inst'] <= 100:
        hold = f'<h2>Who owns the shares</h2><p>Promoters hold about {I["ins"]:.1f}% and institutions about {I["inst"]:.1f}%. The rest is with the public and others.</p>'
    evs = [e for e in EV if e[2] == s['s'] and e[1] >= t0][:5]
    evh = '<h2>Upcoming events</h2><ul>' + ''.join(f'<li>{dmy(e[1])}: {E(str(e[3])[:120])}</li>' for e in evs) + '</ul>' if evs else ''
    sim = [x for x in groups.get(k, []) if x['s'] != s['s']][:8]
    simh = f'<h2>Similar companies</h2><table>{"".join(map(srow, sim))}</table>' + (f'<p><a href="/{secpath[k]}">All {E(k)} shares</a></p>' if k in secpath else '') if sim else ''
    qh, ql = faq([(f'What is the {nm} share price today?', f'{nm} was at {inr(s["c"], 2)} on {TODAY}, {s["p"]:+.2f}% on the day.'),
                  (f'What is the 52-week high and low of {nm}?', hi52 and lo52 and f'The 52-week high is {inr(hi52, 2)} and the low is {inr(lo52, 2)}.'),
                  (f'What is the market cap of {nm}?', f'About ₹{ind(s["mc"])} crore.'),
                  (f'What is the F&O lot size of {nm}?', f and f.get('lot') and f'One lot is {f["lot"]} shares.')])
    page(path, f'{nm} share price today ({s["s"]}): P/E, results, 52-week high | MarketVedaPro',
         f'{nm} share price {inr(s["c"], 2)} ({s["p"]:+.2f}%) on {TODAY}. Market cap ₹{ind(s["mc"])} Cr' + (f', P/E {pe:g}' if pe else '') + (f', 52-week high {inr(hi52, 2)}' if hi52 else '') + '. Quarterly results, events and similar shares.',
         f'<p class="mut"><a href="/stocks/">Stocks</a> › ' + (f'<a href="/{secpath[k]}">{E(k)}</a> › ' if k in secpath else '') + f'{E(s["s"])}</p><h1>{E(nm)} share price</h1><p class="mut">NSE: {E(s["s"])} · as of {TODAY}</p>'
         f'<p>{E(say)}</p><table>{tb}</table><a class="cta" href="/#stock-{E(s["s"])}">Live chart, fundamentals and events</a>{qt}{hold}{evh}{simh}{qh}',
         [ql, crumbs(('Home', ''), ('Stocks', 'stocks/'), (nm, path))], '0.6')

if after_close and groups:
    for k, L in groups.items():
        tb = ''
        for s in L:
            I = F.get(s['s']) or {}
            pe = f'{s["c"] / I["eps"]:.1f}' if I.get('eps') and I['eps'] > 0 else '–'
            tb += f'<tr><td><a href="/stock/{E(s["s"])}/">{E(re.sub(r" (Limited|Ltd.?)$", "", s["n"]))}</a></td><td class="r">{inr(s["c"], 2)}</td><td class="r {"up" if s["p"] >= 0 else "dn"}">{s["p"]:+.2f}%</td><td class="r">{ind(s["mc"])}</td><td class="r">{pe}</td></tr>'
        ipe = (IND.get(k) or {}).get('pe')
        up = sum(1 for s in L if s['p'] > 0)
        page(secpath[k], f'{k} stocks in India: list by market cap with price and P/E | MarketVedaPro',
             f'{len(L)} {k} companies on NSE by market cap, with share price, day change and P/E on {TODAY}. Largest: ' + ', '.join(re.sub(r' (Limited|Ltd.?)$', '', s['n']) for s in L[:3]) + '.',
             f'<p class="mut"><a href="/stocks/">Stocks</a> › {E(k)}</p><h1>{E(k)} stocks</h1><p>{len(L)} large {E(k)} companies on NSE, biggest first. {up} of them rose on {TODAY}.' + (f' The typical P/E in this industry is {ipe:g}.' if ipe else '') + '</p>'
             f'<table><tr><th>Company</th><th class="r">Price</th><th class="r">Change</th><th class="r">Market cap (₹ Cr)</th><th class="r">P/E</th></tr>{tb}</table>', [crumbs(('Home', ''), ('Stocks', 'stocks/'), (k, secpath[k]))], '0.6')
    page('stocks/', 'All stocks: share prices of the 600 largest NSE companies by industry | MarketVedaPro',
         'Share price pages of the 600 largest companies on NSE, grouped by industry and in alphabetical order.',
         '<h1>Stocks</h1><h2>By industry</h2><p>' + ' · '.join(f'<a href="/{secpath[k]}">{E(k)}</a> ({len(groups[k])})' for k in sorted(groups)) + '</p><h2>A to Z</h2><p>'
         + ' · '.join(f'<a href="/stock/{E(s["s"])}/">{E(re.sub(r" (Limited|Ltd.?)$", "", s["n"]))}</a>' for s in sorted(top, key=lambda s: s['n'].lower())) + '</p>', [crumbs(('Home', ''), ('Stocks', 'stocks/'))], '0.7')
else:
    if os.path.isfile('stocks/index.html'):
        PAGES.append(('stocks/', '0.7'))
    for d in sorted(os.listdir('sector') if os.path.isdir('sector') else []):
        PAGES.append((f'sector/{d}/', '0.6'))

# ---------- sitemap ----------
seen, urls = set(), [('', '1.0'), ('welcome.html', '0.5'), ('privacy/', '0.3')] + PAGES
xml = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
CHANGED.add('')
for p, pr in urls:
    if p in seen:
        continue
    seen.add(p)
    q = E(urllib.parse.quote(p, safe='/'))  # M&M -> M%26M, then XML-escaped
    mod = f'{NOW:%Y-%m-%d}' if p in CHANGED else OLDMOD.get(q) or f'{NOW:%Y-%m-%d}'
    xml.append(f'  <url><loc>{SITE}/{q}</loc><lastmod>{mod}</lastmod><priority>{pr}</priority></url>')
xml.append('</urlset>')
open('sitemap.xml', 'w').write('\n'.join(xml) + '\n')
print('seo pages:', len(seen), 'changed:', len(CHANGED))
