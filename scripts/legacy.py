"""Data for the original MarketVedaPro page (the October design).

Reads data/live.json written by update.py (every NSE stock, sectors, IPOs, dP Gold) and adds what the
original page needs from Yahoo Finance and Google News. Writes, all real figures only:
  data/live.js        window.LIVE = {...}   (read by the page on load)
  data/legacy.json    the same object       (re-read by the page every minute)
  data/universe.json  every traded NSE stock, for search and stock pages
  data/quotes.json    price and day change for every traded NSE stock
A figure a source does not give is left out; the page then keeps showing its last known value.
"""
import json, os, re, time, html, datetime as dt, urllib.request, urllib.parse, xml.etree.ElementTree as ET

from update import prev_close

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
D = os.path.join(ROOT, 'data')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)


def get(url, tries=3):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA}), timeout=25) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            print('retry', url[:80], e)
            time.sleep(2 + 3 * i)
    return None


def getj(url):
    t = get(url)
    try:
        return json.loads(t) if t else None
    except Exception:
        return None


def chart(sym, rng='1d', interval='5m'):
    j = getj(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range={rng}&interval={interval}&includePrePost=false')
    try:
        return j['chart']['result'][0]
    except Exception:
        return None


def quote(sym):
    """Full index quote in the original page's shape: v, prev, ch, pct, high, low, open, t."""
    r = chart(sym)
    if not r:
        return None
    m = r['meta']
    v, prev = m.get('regularMarketPrice'), prev_close(sym, m)  # chartPreviousClose alone can be a day too old
    if not v or not prev:
        return None
    q = (r.get('indicators', {}).get('quote') or [{}])[0]
    opens = [x for x in (q.get('open') or []) if x]
    return {'v': round(v, 2), 'prev': round(prev, 2), 'ch': round(v - prev, 2), 'pct': round((v - prev) / prev * 100, 2),
            'high': round(m['regularMarketDayHigh'], 2) if m.get('regularMarketDayHigh') else None,
            'low': round(m['regularMarketDayLow'], 2) if m.get('regularMarketDayLow') else None,
            'open': round(opens[0], 2) if opens else None, 't': m.get('regularMarketTime')}


def closes(sym, n=8):
    r = chart(sym, '1mo', '1d')
    if not r:
        return []
    ts, cl = r.get('timestamp') or [], (r.get('indicators', {}).get('quote') or [{}])[0].get('close') or []
    days = [(dt.datetime.fromtimestamp(t, IST).date(), round(c, 2)) for t, c in zip(ts, cl) if c]
    # Yahoo sometimes drops the last session's daily bar: put it back from the 1-day chart's previous close
    try:
        if days:
            today = days[-1][0]
            pw = today - dt.timedelta(days=1)
            while pw.weekday() >= 5:
                pw -= dt.timedelta(days=1)
            if len(days) > 1 and days[-2][0] < pw:
                k = chart(sym)
                pc = k and k.get('meta', {}).get('chartPreviousClose')
                if pc:
                    days.insert(len(days) - 1, (pw, round(pc, 2)))
    except Exception:
        pass
    out = [[d.strftime('%-d %b'), c] for d, c in days]
    return out[-n:]


IDX = {'NIFTY': '^NSEI', 'SENSEX': '^BSESN', 'BANKNIFTY': '^NSEBANK', 'MIDCAP': 'NIFTY_MIDCAP_100.NS', 'SMALLCAP': '^CNXSC', 'VIX': '^INDIAVIX'}
GLOBAL = [('Dow Jones', '^DJI'), ('S&P 500', '^GSPC'), ('Nasdaq', '^IXIC'), ('Nikkei 225', '^N225'), ('Hang Seng', '^HSI'), ('FTSE 100', '^FTSE'), ('US 10Y yield', '^TNX')]
# the original page's 25 Nifty heavyweights (its own keys; M&M is stored as MM)
HEAVY = ['RELIANCE', 'BHARTIARTL', 'HDFCBANK', 'ICICIBANK', 'TCS', 'SBIN', 'BAJFINANCE', 'LT', 'INFY', 'KOTAKBANK', 'HINDUNILVR', 'ADANIPORTS',
         'SUNPHARMA', 'TITAN', 'AXISBANK', 'HCLTECH', 'MARUTI', 'MM', 'ADANIENT', 'ITC', 'ULTRACEMCO', 'ETERNAL', 'JSWSTEEL', 'NTPC', 'BAJAJ-AUTO']
NEWSQ = [('Markets', 'sensex nifty stock market'), ('IPO', 'IPO GMP subscription India'), ('Results', 'quarterly results shares'), ('Economy', 'RBI rupee India economy')]


def news():
    out, seen = [], set()
    for tag, q in NEWSQ:
        t = get('https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': q + ' when:1d', 'hl': 'en-IN', 'gl': 'IN', 'ceid': 'IN:en'}))
        if not t:
            continue
        try:
            items = ET.fromstring(t).iter('item')
        except Exception:
            continue
        for it in list(items)[:6]:
            title, link, src = it.findtext('title') or '', it.findtext('link') or '', it.findtext('source') or ''
            pub = it.findtext('pubDate')
            if src and title.endswith(' - ' + src):
                title = title[:-len(' - ' + src)]
            if not title or title in seen:
                continue
            seen.add(title)
            try:
                d = dt.datetime.strptime(pub, '%a, %d %b %Y %H:%M:%S %Z').replace(tzinfo=dt.timezone.utc).astimezone(IST)
            except Exception:
                d = None
            out.append({'tag': tag, 't': html.unescape(title), 's': src, 'd': d.strftime('%-d %b, %-I:%M %p') if d else '', 'u': link, '_ts': d.timestamp() if d else 0})
    out.sort(key=lambda x: -x['_ts'])
    for x in out:
        x.pop('_ts', None)
    return out[:16]


def main():
    base = json.load(open(os.path.join(D, 'live.json')))
    old = {}
    try:
        old = json.load(open(os.path.join(D, 'legacy.json')))
    except Exception:
        pass
    members = old.get('members') or json.load(open(os.path.join(D, 'members.json')))
    L = {}
    open_now = NOW.weekday() < 5 and (9 * 60 + 15) <= NOW.hour * 60 + NOW.minute <= (15 * 60 + 30)
    L['label'] = NOW.strftime('%-d %b %Y, %-I:%M %p IST')
    L['updated'] = NOW.isoformat(timespec='seconds')
    L['state'] = 'open' if open_now else 'closed'

    L['idx'] = {k: q for k, s in IDX.items() if (q := quote(s))} or old.get('idx', {})
    for key, sym in (('usdinr', 'INR=X'), ('brent', 'BZ=F'), ('goldSpot', 'GC=F')):
        q = quote(sym)
        if q:
            L[key] = q
        elif old.get(key):
            L[key] = old[key]
    L['nifty8'] = closes('^NSEI') or old.get('nifty8', [])
    g = []
    for name, sym in GLOBAL:
        q = quote(sym)
        if q:
            g.append([name, q['v'], q['pct'], q['t']])
    L['global'] = g or old.get('global', [])

    st = {s['s']: s for s in base.get('stocks', [])}
    L['stocks'] = {k: {'v': st[n]['c'], 'pct': st[n]['p']} for k in HEAVY if (n := ('M&M' if k == 'MM' else k)) in st}
    n50 = [(s, n) for s, n in members['n50']['list'] if s in st]
    ranked = sorted(n50, key=lambda x: -st[x[0]]['p'])
    L['gainers'] = [[s, n, st[s]['p']] for s, n in ranked[:5]]
    L['losers'] = [[s, n, st[s]['p']] for s, n in ranked[::-1][:5]]
    L['breadth'] = {'up': sum(1 for s, _ in n50 if st[s]['p'] > 0), 'n': len(n50), 'label': 'Nifty 50 stocks'}
    for grp, gk, lk in (('mid', 'midg', 'midl'), ('small', 'smallg', 'smalll')):
        lst = sorted([(n, st[s]['p']) for s, n in members[grp]['list'] if s in st], key=lambda x: -x[1])
        L[gk] = [[n, p] for n, p in lst[:5]]
        L[lk] = [[n, p] for n, p in lst[::-1][:5]]
    L['members'] = members
    L['sectors'] = sorted(base.get('sectors', []), key=lambda x: -x[1]) or old.get('sectors', [])
    L['universe'] = {'stocks': len(st), 'quotes': len(st), 'at': NOW.strftime('%-d %b, %-I:%M %p')}

    gold = base.get('gold') or {}
    if gold.get('g24'):
        g10, kg = gold['g24'], gold.get('s')
        L['metals'] = {'date': NOW.strftime('%-d %b %Y, %-I:%M %p'), 'src': gold.get('src', 'dP Gold'),
                       'ibja': {'sess': NOW.strftime('%-d %b') + ' · live', 'g999': round(g10 / 10), 'g999_10': round(g10),
                                'ag': round(kg / 1000, 2) if kg else None, 'src': 'dP Gold'}}
        # daily history built from this job's own readings: [day, 24K per 10 g, silver per kg], last 10 days
        hist = [h for h in old.get('metals', {}).get('hist', []) if h[0] != NOW.strftime('%-d %b')]
        L['metals']['hist'] = (hist + [[NOW.strftime('%-d %b'), round(g10), round(kg) if kg else None]])[-10:]
    elif old.get('metals'):
        L['metals'] = old['metals']

    nw = news()
    L['news'] = nw if len(nw) > 3 else old.get('news', [])
    L['logos'] = []
    L['nse'] = {k: L['universe']['at'] for k in ('n50', 'mid', 'small')}

    json.dump(L, open(os.path.join(D, 'legacy.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
    open(os.path.join(D, 'live.js'), 'w').write('window.LIVE=' + json.dumps(L, ensure_ascii=False, separators=(',', ':')) + ';\n')
    # every traded NSE stock, for search and stock pages
    json.dump({'s': [[s['s'], s['n'], 'NSE', None, ''] for s in base.get('stocks', [])]}, open(os.path.join(D, 'universe.json'), 'w'), ensure_ascii=False, separators=(',', ':'))
    cols = ['price', 'pct', 'prev', 'mcap', 't']
    tq = int(dt.datetime.fromisoformat(base['t']).timestamp()) if base.get('t') else int(time.time())
    q = {s['s']: [s['c'], s['p'], round(s['c'] / (1 + s['p'] / 100), 2) if s['p'] > -100 else None, s.get('mc'), tq] for s in base.get('stocks', [])}
    json.dump({'cols': cols, 'q': q}, open(os.path.join(D, 'quotes.json'), 'w'), separators=(',', ':'))
    print('legacy: idx', list(L['idx']), 'stocks', len(L['stocks']), 'news', len(L['news']), 'metals', bool(L.get('metals')), 'universe', len(st))


if __name__ == '__main__':
    main()
