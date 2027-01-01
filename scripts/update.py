"""MarketVedaPro live data job.

Writes data/live.json with real market data only. Nothing here is estimated or invented:
a figure that a source does not publish is left out, and the site shows "–" for it.

Sources
  idx, cues, sectors  Yahoo Finance chart API
  stocks              NSE "stocks traded" list (every traded NSE stock)
  fno                 NSE "securities in F&O" index + NSE lot-size file + NSE OI spurts
  results dates       NSE event calendar
  ipos                NSE current, upcoming and past issues (official: dates, price, lot, registrar,
                      subscription by category); ipowatch.in for GMP (unofficial, labelled so),
                      issue size and the BSE SME issues NSE does not list
  gold / silver       dP Gold live rate broadcast
  tw (tomorrow watch) built from today's real closing moves after 3:30 PM IST,
                      with a track record checked against the next session's close

Runs on a schedule during Indian market hours only (see .github/workflows/data.yml).
It never loops or restarts itself.
"""
import csv, io, json, os, re, time, datetime as dt, urllib.request, urllib.parse, http.cookiejar
import ipo_extra as IX
import faulthandler, socket, sys
socket.setdefaulttimeout(30)
faulthandler.dump_traceback_later(420, exit=False, file=sys.stderr)

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
OUT = os.path.join(ROOT, 'data', 'live.json')
TRACK = os.path.join(ROOT, 'data', 'track.json')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
NOW = dt.datetime.now(IST)

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))


def get(url, ref=None, tries=3):
    last = None
    for i in range(tries):
        try:
            h = {'User-Agent': UA, 'Accept': 'application/json,text/plain,*/*', 'Accept-Language': 'en-US,en;q=0.9'}
            if ref:
                h['Referer'] = ref
            with op.open(urllib.request.Request(url, headers=h), timeout=25) as r:
                return r.read().decode('utf-8', 'replace')
        except Exception as e:
            last = e
            time.sleep(2 + i * 3)
    print('FAILED', url[:110], last)
    return None


def getj(url, ref=None):
    t = get(url, ref)
    try:
        return json.loads(t) if t else None
    except Exception:
        return None


def fnum(v):
    try:
        if v in (None, '', '-'):
            return None
        return float(str(v).replace(',', ''))
    except Exception:
        return None


# ---------------- Yahoo: indices, global cues, sectors ----------------
def prev_close(sym, m):
    """The close of the session before the latest one. Yahoo's chartPreviousClose/previousClose
    can point a day too far back, so read it from the daily bars instead."""
    fc = m.get('fulldayChange', m.get('regularMarketChange'))
    if m.get('regularMarketPrice') and isinstance(fc, (int, float)):  # Yahoo's own day change wins
        return m['regularMarketPrice'] - fc
    try:
        j = getj(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=10d&interval=1d')
        r = j['chart']['result'][0]
        ts, cs = r['timestamp'], r['indicators']['quote'][0]['close']
        off = (r['meta'].get('gmtoffset') or 19800)
        day = lambda t: dt.datetime.utcfromtimestamp(t + off).date()
        last = day(m.get('regularMarketTime') or ts[-1])
        prior = [(day(t), c) for t, c in zip(ts, cs) if day(t) < last]
        # Yahoo sometimes leaves the newest daily close empty; skipping it would compare with the session before
        pw = last - dt.timedelta(days=1)
        while pw.weekday() >= 5:
            pw -= dt.timedelta(days=1)
        if prior and prior[-1][1] is not None and prior[-1][0] >= pw:  # a gap (missing bar or a holiday) -> ask the 1-day chart
            return prior[-1][1]
        try:  # the 1-day chart's previous close is the last session's close
            k = getj(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=1d&interval=5m')['chart']['result'][0]['meta']
            if k.get('chartPreviousClose'):
                return k['chartPreviousClose']
        except Exception:
            pass
        filled = [c for d, c in prior if c is not None]
        if filled:
            return filled[-1]
    except Exception:
        pass
    return m.get('chartPreviousClose') or m.get('previousClose')


def yq(sym, spark=False):
    rng = '&range=1d&interval=5m' if spark else '&range=5d&interval=1d'
    j = getj(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?includePrePost=false{rng}')
    try:
        res = j['chart']['result'][0]
        m = res['meta']
        c = m['regularMarketPrice']
        pc = prev_close(sym, m)
        out = {'c': round(c, 2), 'p': round((c - pc) / pc * 100, 2)}
        if spark:
            closes = [round(x, 2) for x in (res.get('indicators', {}).get('quote', [{}])[0].get('close') or []) if x]
            if len(closes) >= 2:
                out['h'] = closes[-60:]
        return out
    except Exception:
        return None


IDX = {'NIFTY': '^NSEI', 'SENSEX': '^BSESN', 'BANKNIFTY': '^NSEBANK', 'MIDCAP': 'NIFTY_MIDCAP_100.NS',
       'SMALLCAP': '^CNXSC', 'VIX': '^INDIAVIX', 'NIFTYIT': '^CNXIT'}
CUES = [('US tech (Nasdaq)', '^IXIC'), ('Dow Jones', '^DJI'), ('S&P 500', '^GSPC'), ('Brent crude', 'BZ=F'),
        ('Nikkei 225', '^N225'), ('Hang Seng', '^HSI')]
SECT = [('IT', '^CNXIT'), ('Bank', '^NSEBANK'), ('Pharma', '^CNXPHARMA'), ('FMCG', '^CNXFMCG'),
        ('Auto', '^CNXAUTO'), ('Metal', '^CNXMETAL'), ('Energy', '^CNXENERGY'), ('Realty', '^CNXREALTY')]


def indices():
    out = {}
    for k, s in IDX.items():
        q = yq(s, spark=k in ('NIFTY', 'SENSEX'))
        if q:
            out[k] = q
    return out


def pct_list(pairs):
    out = []
    for name, sym in pairs:
        q = yq(sym)
        if q:
            out.append([name, q['p']])
    return out


# ---------------- NSE ----------------
NSE = 'https://www.nseindia.com'


def nse_session():
    get(NSE + '/', None)
    get(NSE + '/market-data/live-equity-market', NSE + '/')



def ca_factors():
    """Bonus / split / consolidation going ex today, as {symbol: price factor}: NSE's live list still compares
    with the old, unadjusted close on the ex-date, so a 1:1 bonus would show as a -50% fall."""
    f = {}
    try:
        ev = json.load(open('data/events.json')).get('e') or []
    except Exception:
        return f
    try:
        hol = set(json.load(open('data/live.json')).get('hol') or [])
    except Exception:
        hol = set()
    # on a weekend or holiday the prices are still the last session's, so its ex-dates still apply
    d = NOW.date()
    while d.weekday() >= 5 or d.isoformat() in hol:
        d -= dt.timedelta(days=1)
    days = {(d + dt.timedelta(days=i)).isoformat() for i in range((NOW.date() - d).days + 1)}
    for e in ev:
        if e[0] != 'a' or e[1] not in days:
            continue
        t, r = str(e[3]), 1.0
        m = re.search(r'bonus\D*?(\d+)\s*:\s*(\d+)', t, re.I)
        if m and int(m.group(2)) > 0:
            r *= (int(m.group(1)) + int(m.group(2))) / int(m.group(2))
        m = re.search(r'from\s*r[se]\.?\s*([\d.]+)[^\d]*?to\s*r[se]\.?\s*([\d.]+)', t, re.I)
        if m and float(m.group(1)) > 0 and float(m.group(2)) > 0:
            r *= float(m.group(1)) / float(m.group(2))
        if r != 1:
            f[e[2]] = f.get(e[2], 1) * r
    return f


def ca_adj(sym, p, F, c=None, pc=None):
    f = F.get(sym)
    if not f or p is None:
        return p
    a = c * f / pc if c and pc else (1 + p / 100) * f  # exact when the price and NSE's unadjusted previous close are known
    return round((a - 1) * 100, 2) if 0.6 < a < 1.6 else p


def size(mcap_cr):
    if mcap_cr is None:
        return None
    return 'L' if mcap_cr >= 20000 else 'M' if mcap_cr >= 5000 else 'S'


# InvITs (series IV) and REITs (series RR) are missing from NSE's equity name list
TRUSTS = {'EMBASSY': 'Embassy Office Parks REIT', 'MINDSPACE': 'Mindspace Business Parks REIT', 'BIRET': 'Brookfield India Real Estate Trust',
          'NXST': 'Nexus Select Trust', 'KRT': 'Knowledge Realty Trust', 'INDIGRID': 'IndiGrid Infrastructure Trust',
          'PGINVIT': 'POWERGRID Infrastructure Investment Trust', 'IRBINVIT': 'IRB InvIT Fund', 'NDRINVIT': 'NDR InvIT Trust'}


def equity_names():
    """Company names from NSE's published equity list (public archive file)."""
    t = get('https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv', NSE + '/')
    sme = get('https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv', NSE + '/')  # SME (Emerge) names too
    print('SME list:', (sme or '')[:160].replace('\n', ' / '))
    out = {}
    for row in list(csv.DictReader(io.StringIO(t or ''))) + list(csv.DictReader(io.StringIO(sme or ''))):
        row = {re.sub(r'[\s_]+', ' ', k.strip().upper()): (v or '').strip() for k, v in row.items() if k}  # SME list spells headers its own way
        row['NAME OF COMPANY'] = row.get('NAME OF COMPANY') or row.get('NAME OF ISSUER') or row.get('COMPANY NAME') or row.get('NAME')
        if row.get('SYMBOL') and row.get('NAME OF COMPANY'):
            out[row['SYMBOL']] = row['NAME OF COMPANY']
            fv = fnum(row.get('FACE VALUE'))
            if fv:
                FV[row['SYMBOL']] = fv
    return out


FV = {}  # symbol -> face value (₹), from the same NSE equity list


DAY = {}
SYMS = []


def day_ranges():
    """Open, day high/low, previous close, volume for the stocks in NSE's broad indices."""
    ref = NSE + '/market-data/live-equity-market'
    # Yahoo Finance quotes, 50 stocks a request (needs its consent cookie and crumb)
    try:
        get('https://fc.yahoo.com/', tries=1)
        cr = (get('https://query2.finance.yahoo.com/v1/test/getcrumb', tries=2) or '').strip()
        syms = SYMS[:]
        for i in range(0, len(syms), 50):
            q = ','.join(x + '.NS' for x in syms[i:i + 50])
            j = getj(f'https://query2.finance.yahoo.com/v7/finance/quote?symbols={urllib.parse.quote(q, safe=",")}&crumb={urllib.parse.quote(cr)}'
                     '&fields=regularMarketOpen,regularMarketDayHigh,regularMarketDayLow,regularMarketPreviousClose,regularMarketVolume,averageDailyVolume10Day,averageDailyVolume3Month,fiftyTwoWeekHigh,fiftyTwoWeekLow')
            for r in ((j or {}).get('quoteResponse') or {}).get('result') or []:
                d = DAY.setdefault(r.get('symbol', '')[:-3], {})
                for k, src in (('o', 'regularMarketOpen'), ('h', 'regularMarketDayHigh'), ('l', 'regularMarketDayLow'), ('pc', 'regularMarketPreviousClose'), ('v', 'regularMarketVolume'), ('av', 'averageDailyVolume3Month'), ('av10', 'averageDailyVolume10Day'), ('hi52', 'fiftyTwoWeekHigh'), ('lo52', 'fiftyTwoWeekLow')):
                    if isinstance(r.get(src), (int, float)) and r[src] > 0:
                        d[k] = r[src]
    except Exception as e:
        print('yahoo quotes failed', e)
    for ix in ():
        j = getj(NSE + '/api/equity-stockIndices?index=' + urllib.parse.quote(ix), ref)
        for r in (j or {}).get('data') or []:
            sym = r.get('symbol')
            if not sym or r.get('priority') == 1:
                continue
            d = DAY.setdefault(sym, {})
            for k, src in (('o', 'open'), ('h', 'dayHigh'), ('l', 'dayLow'), ('pc', 'previousClose'), ('v', 'totalTradedVolume'), ('val', 'totalTradedValue')):
                x = fnum(r.get(src))
                if x is not None:
                    d[k] = x
    out = {k: v for k, v in DAY.items() if any(x is not None for x in v.values())}
    json.dump({'t': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds'), 'd': out},
              open(os.path.join(os.path.dirname(OUT), 'day.json'), 'w'), separators=(',', ':'))
    print('day ranges', sum(1 for v in out.values() if 'h' in v), 'volumes', sum(1 for v in out.values() if v.get('v')))


def nse_stocks():
    ref = NSE + '/market-data/stocks-traded'
    j = getj(NSE + '/api/live-analysis-stocksTraded', ref)
    rows = (j or {}).get('total', {}).get('data') or []
    if rows:
        print('stocksTraded sample row:', {k: rows[0].get(k) for k in ('symbol', 'lastPrice', 'totalMarketCap', 'issuedCap')})
    names = {**TRUSTS, **equity_names()}
    print('equity names:', len(names))
    out, CA = {}, ca_factors()
    # NSE has sent market cap in ₹ lakh and in ₹ crore on different days: tell which from the biggest company
    top = max([fnum(r.get('totalMarketCap')) or 0 for r in rows] or [0])
    div = 1e7 if top > 1e12 else 100 if top > 2e7 else 1
    for r in rows:
        try:
            DAY.setdefault(r['symbol'], {}).update({'v': fnum(r.get('totalTradedVolume')), 'val': fnum(r.get('totalTradedValue'))})
        except Exception:
            pass
        if r.get('series') not in ('EQ', 'BE', 'BZ', 'SM', 'ST', 'IV', 'RR') or re.search(r'-RE\d*$', str(r.get('symbol') or '')):
            continue  # rights entitlements (-RE) are not shares
        try:
            c = float(r['lastPrice'])
            mc = fnum(r.get('totalMarketCap'))
            if mc:
                mc = round(mc / div, 0)  # ₹ crore
            else:
                sh = fnum(r.get('issuedCap'))  # shares issued
                mc = round(sh * c / 1e7, 0) if sh else None  # ₹ crore
            sym = r['symbol']
            out[sym] = {'s': sym, 'n': names.get(sym) or sym, 'c': c, 'p': ca_adj(r['symbol'], round(float(r['pchange']), 2), CA, c, fnum(r.get('previousClose'))),
                        'mc': mc, 'z': size(mc)}
            if FV.get(sym):
                out[sym]['fv'] = FV[sym]
        except Exception:
            pass
    return list(out.values())


def official_close(stocks):
    """After the session, NSE's official close (from the day's bhavcopy) replaces the last traded price.
    They differ when the last trades swing (SME upper-circuit trades at 15:25 vs a 19.80 close, for example)."""
    now = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30)))
    if now.weekday() < 5 and (9, 0) <= (now.hour, now.minute) < (15, 45):
        return None                      # session running (or the close not settled yet): live prices
    day = now.date() if now.weekday() < 5 and (now.hour, now.minute) >= (15, 45) else now.date() - dt.timedelta(days=1)
    while day.weekday() > 4:             # before the open or on a weekend: the last session's close
        day -= dt.timedelta(days=1)
    ist = day
    got = {}
    for url in (f'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{ist:%d%m%Y}.csv',
                f'https://nsearchives.nseindia.com/archives/sme/bhavcopy/sme{ist:%d%m%y}.csv'):
        t = get(url, NSE + '/', tries=2)
        if not t or t.lstrip()[:1] == '<':
            continue
        rows = list(csv.reader(io.StringIO(t)))
        if not rows:
            continue
        h = [x.strip().upper() for x in rows[0]]
        ix = lambda *n: next((h.index(x) for x in n if x in h), None)
        cs, cr, cc, cp = ix('SYMBOL'), ix('SERIES'), ix('CLOSE_PRICE', 'CLOSE'), ix('PREV_CLOSE', 'PREV_CL_PR', 'PREVCLOSE')
        if None in (cs, cc):
            continue
        for r in rows[1:]:
            try:
                if cr is not None and r[cr].strip() not in ('EQ', 'BE', 'BZ', 'SM', 'ST', 'IV', 'RR'):
                    continue
                c, pc = fnum(r[cc].strip()), fnum(r[cp].strip()) if cp is not None else None
                if c:
                    got[r[cs].strip()] = (c, pc)
            except Exception:
                pass
    if len(got) < 500:
        print('official close: bhavcopy not out yet', len(got))
        return None
    n, CA = 0, ca_factors()
    for x in stocks:
        v = got.get(x['s'])
        if not v:
            continue
        c, pc = v
        if not pc and x.get('p') is not None and x.get('c'):
            pc = x['c'] / (1 + x['p'] / 100)
        x['c'] = c
        if pc:
            x['p'] = ca_adj(x['s'], round((c - pc) / pc * 100, 2), CA, c, pc)
        n += 1
    print('official close applied to', n, 'stocks')
    return ist.isoformat()


# ---- registrar company ids, saved while an IPO is on the registrar's allotment page ----
# Registrars drop an IPO from their list a few days after listing; keeping the id lets the in-app
# allotment check keep working for as long as the registrar still answers for it.
WORKER = 'https://marketvedapro-data.vanapalli-veerasankar-927.workers.dev'
REGK = [(r'kfin|karvy', 'kfin'), (r'mufg|link\s*intime|intime', 'mufg'), (r'bigshare', 'bigshare'), (r'skyline', 'skyline'),
        (r'purva', 'purva'), (r'maashitla', 'maashitla')]


def co_key(n):
    n = re.sub(r'\(.*?\)', ' ', str(n or '').lower())
    n = re.sub(r'\b(limited|ltd|ipo|sme|the|india|pvt|private)\b\.?', ' ', n)
    return re.sub(r'[^a-z0-9]+', ' ', n).strip()


def reg_ids(ipos, old):
    prev = {(x.get('n') or '').lower(): x.get('rid') for x in (old or []) if x.get('rid')}
    lists = {}
    for i in ipos:
        if prev.get((i.get('n') or '').lower()):
            i['rid'] = prev[(i.get('n') or '').lower()]
        if i.get('st') not in ('closed', 'allot', 'listed'):
            continue
        rk = next((k for r, k in REGK if re.search(r, i.get('reg') or '', re.I)), None)
        if not rk or (i.get('rid') and i['rid'][0] == rk):
            continue
        if rk not in lists:
            j = getj(WORKER + '/companies?reg=' + rk)
            lists[rk] = (j or {}).get('companies') or []
        k = co_key(i.get('n'))
        c = next((c for c in lists[rk] if co_key(c['name']) == k), None) or \
            next((c for c in lists[rk] if co_key(c['name']).startswith(k) or k.startswith(co_key(c['name']))), None) if k else None
        if c:
            i['rid'] = [rk, str(c['id'])]
    print('registrar ids:', sum(1 for i in ipos if i.get('rid')))


def nse_listing(ipos):
    """NSE's own listing date (and on that day the opening price) for issues without a listing price. InvITs and REITs also
    get their own timetable: allotment about 3 and listing about 6 working days after closing, not T+1 / T+3 like shares."""
    today = NOW.date()
    for i in ipos:
        trust = bool(re.search(r'\b(invit|reit)\b', i.get('n') or '', re.I))
        if i.get('st') not in ('closed', 'allot', 'listed') or i.get('lp') or not i.get('sym'):
            continue
        close = IX.ddmon(i.get('close'), today)
        if not close:
            continue
        if trust:
            i['allot'], i['refund'], i['list'] = short(add_workdays(close, 3)), short(add_workdays(close, 4)), short(add_workdays(close, 6))
            i['demat'] = i['refund']
        q = NSE + '/api/NextApi/apiClient/GetQuoteApi?functionName='
        s = urllib.parse.quote(i['sym'])
        try:
            ser = ((getj(q + 'getMetaData&symbol=' + s, NSE + '/') or {}).get('activeSeries') or [None])[0]
            e = ((getj(q + f'getSymbolData&marketType=N&series={ser}&symbol={s}', NSE + '/') or {}).get('equityResponse') or [{}])[0] if ser else {}
            ld = nse_date(str((e.get('secInfo') or {}).get('listingDate') or '').split(' ')[0])
            if ld and close < ld <= today + dt.timedelta(days=15):  # an older date is an earlier private listing
                i['list'] = short(ld)
                op = fnum((e.get('metaData') or {}).get('open'))
                if ld == today and op:
                    i['lp'] = op
            print('NSE listing', i['n'], ser, ld, i.get('lp'))
        except Exception as x:
            print('NSE listing', i.get('n'), x)
        d = {k: IX.ddmon(i.get(k), today) for k in ('open', 'close', 'allot', 'list')}
        if all(d.values()):
            i['st'] = ipo_status(d['open'], d['close'], d['allot'], d['list'])


def listing_prices(ipos):
    """Listing price = the opening price on listing day, from NSE's bhavcopy for that date, where no source gave it."""
    miss = [i for i in ipos if i.get('st') == 'listed' and not i.get('lp') and i.get('sym') and i.get('list')]
    days = {}
    for i in miss:
        d = None
        for y in (dt.date.today().year, dt.date.today().year - 1):
            try:
                d = dt.datetime.strptime(f"{i['list']} {y}", '%d %b %Y').date()
            except Exception:
                continue
            if d <= dt.date.today():
                break
        if d:
            days.setdefault(d, []).append(i)
    n = 0
    for d, L in days.items():
        t = get(f'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv', NSE + '/', tries=2)
        if not t or t.lstrip()[:1] == '<':
            continue
        rows = list(csv.reader(io.StringIO(t)))
        h = [x.strip().upper() for x in rows[0]]
        if 'SYMBOL' not in h or 'OPEN_PRICE' not in h:
            continue
        cs, co = h.index('SYMBOL'), h.index('OPEN_PRICE')
        op = {r[cs].strip(): fnum(r[co].strip()) for r in rows[1:] if len(r) > co}
        for i in L:
            if op.get(i['sym']):
                i['lp'] = op[i['sym']]; n += 1
    print('listing prices filled from bhavcopy:', n, 'of', len(miss))


def nse_date(s):
    for f in ('%d-%b-%Y', '%d-%B-%Y', '%d %b %Y', '%Y-%m-%d'):
        try:
            return dt.datetime.strptime(str(s).strip()[:11], f).date()
        except Exception:
            pass
    return None


def short(d):
    return d.strftime('%-d %b') if d else None


def results_due():
    """symbol -> date of an upcoming board meeting on financial results (next 10 days)."""
    j = getj(NSE + '/api/event-calendar', NSE + '/companies-listing/corporate-filings-event-calendar')
    out, today = {}, NOW.date()
    for r in j or []:
        if 'result' not in str(r.get('purpose', '')).lower():
            continue
        d = nse_date(r.get('date'))
        if d and today <= d <= today + dt.timedelta(days=10):
            s = r.get('symbol')
            if s and (s not in out or d < out[s]):
                out[s] = d
    return out


_LOTS = None


def lot_sizes():
    global _LOTS
    if _LOTS is not None:
        return _LOTS
    t = get('https://nsearchives.nseindia.com/content/fo/fo_mktlots.csv', NSE + '/')
    out = {}
    if not t:
        return out
    for row in csv.reader(io.StringIO(t)):
        if len(row) < 3 or row[1].strip().upper() == 'SYMBOL':
            continue
        sym = row[1].strip()
        for v in row[2:]:
            n = fnum(v.strip())
            if n:
                out[sym] = int(n)
                break
    _LOTS = out
    return out


def _ymd(v):
    for f in ('%d-%b-%Y', '%d-%b-%Y %H:%M:%S'):
        try:
            return dt.datetime.strptime(str(v).strip(), f).strftime('%Y-%m-%d')
        except Exception:
            pass
    return None


def market_events():
    """Every stock's corporate actions and board meetings from a few days ago to six weeks ahead (NSE), for the Events page."""
    ist = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)
    a, b = (ist - dt.timedelta(days=30)).date(), (ist + dt.timedelta(days=60)).date()
    ref = NSE + '/companies-listing/corporate-filings-actions'
    out, seen = [], set()
    for idx in ('equities', 'sme'):
        j = getj(NSE + '/api/corporates-corporateActions?index=%s&from_date=%s&to_date=%s' % (idx, a.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y')), ref)
        for r in (j.get('data') if isinstance(j, dict) else j) or []:
            d, sub = _ymd(r.get('exDate')), re.sub(r'\s+', ' ', str(r.get('subject') or '')).strip()
            k = ('a', d, r.get('symbol'), sub.lower())
            if d and sub and r.get('symbol') and k not in seen:
                seen.add(k); out.append(['a', d, r['symbol'], sub, _ymd(r.get('recDate')) or ''])
        j = getj(NSE + '/api/corporate-board-meetings?index=%s&from_date=%s&to_date=%s' % (idx, a.strftime('%d-%m-%Y'), b.strftime('%d-%m-%Y')), ref)
        for r in (j.get('data') if isinstance(j, dict) else j) or []:
            d, pu, de = _ymd(r.get('bm_date')), str(r.get('bm_purpose') or '').strip(), str(r.get('bm_desc') or '').strip()
            if len(pu) > 60 and len(de) < 60:
                pu, de = de, pu
            k = ('m', d, r.get('bm_symbol'))
            if d and pu and r.get('bm_symbol') and pu.lower() != 'board meeting intimation' and k not in seen:
                seen.add(k); out.append(['m', d, r['bm_symbol'], pu, de[:200]])
    out.sort(key=lambda x: (x[1], x[2]))
    if out:
        with open('data/events.json', 'w') as f:
            json.dump({'t': dt.datetime.now(dt.timezone.utc).isoformat(), 'e': out}, f, separators=(',', ':'))
    print('market events', len(out))


OC_IDX = ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50')


def _ocf(v):
    try:
        return None if v in (None, '', '-') else round(float(v), 2)
    except Exception:
        return None


def option_chain(sym, opened):
    """Calls and puts around the current price for the nearest expiry (same shape as the data server's /oc)."""
    q = urllib.parse.quote(sym)
    info = getj(NSE + '/api/option-chain-contract-info?symbol=' + q, NSE + '/option-chain')
    exps = (info or {}).get('expiryDates') or []
    if not exps:
        return None
    e = exps[0]
    typ = 'Indices' if sym in OC_IDX else 'Equity'
    j = getj(NSE + '/api/option-chain-v3?type=%s&symbol=%s&expiry=%s' % (typ, q, urllib.parse.quote(e)), NSE + '/option-chain')
    data = ((j or {}).get('records') or {}).get('data') or []
    if not data:
        return None
    leg = lambda x: {'l': _ocf(x.get('lastPrice')), 'ch': _ocf(x.get('change')), 'p': _ocf(x.get('pChange')), 'oi': _ocf(x.get('openInterest')),
                     'coi': _ocf(x.get('changeinOpenInterest')), 'iv': _ocf(x.get('impliedVolatility')), 'v': _ocf(x.get('totalTradedVolume')),
                     'b': _ocf(x.get('buyPrice1')), 'a': _ocf(x.get('sellPrice1'))} if x else None
    rows, u = [], None
    for r in data:
        if r.get('strikePrice') is None:
            continue
        u = u or _ocf((r.get('CE') or r.get('PE') or {}).get('underlyingValue'))
        rows.append({'k': _ocf(r['strikePrice']), 'c': leg(r.get('CE')), 'p': leg(r.get('PE'))})
    if not rows or not u:
        return None
    rows.sort(key=lambda r: r['k'])
    at = next((i for i, r in enumerate(rows) if r['k'] >= u), len(rows) - 1)
    top = lambda side: max([r for r in rows if (r['k'] >= u if side == 'c' else r['k'] <= u)] or rows, key=lambda r: (r[side] or {}).get('oi') or 0)['k']
    tot = lambda side: sum(((r[side] or {}).get('oi') or 0) for r in rows)
    return {'s': sym, 'type': typ, 'u': u, 'e': e, 'exps': exps[:8], 'rows': rows[max(0, at - 10):at + 10],
            'res': top('c'), 'sup': top('p'), 'pcr': round(tot('p') / tot('c'), 2) if tot('c') else None,
            't': dt.datetime.now(dt.timezone.utc).isoformat(), 'open': opened, 'snap': 1}


def option_chains(fno, opened):
    """Saved copies the app falls back to when NSE refuses the data server."""
    os.makedirs('data/oc', exist_ok=True)
    syms = list(OC_IDX) + [x['s'] for x in sorted(fno or [], key=lambda x: -abs(x.get('p') or 0))[:30]]
    n, miss, end = 0, 0, time.time() + 100
    for sym in syms:
        if time.time() > end or miss >= 4:
            print('option chains: NSE is slow, stopping early')
            break
        try:
            oc = option_chain(sym, opened)
        except Exception as e:
            print('oc', sym, e)
            oc = None
        miss = 0 if oc else miss + 1
        if oc:
            with open('data/oc/%s.json' % re.sub(r'[^A-Z0-9&-]', '', sym), 'w') as f:
                json.dump(oc, f, separators=(',', ':'))
            n += 1
    print('option chains saved', n)


def oi_change():
    j = getj(NSE + '/api/live-analysis-oi-spurts-underlyings', NSE + '/market-data/oi-spurts')
    out = {}
    for r in (j or {}).get('data', []):
        prev, chg = fnum(r.get('prevOI')), fnum(r.get('changeInOI'))
        if r.get('symbol') and prev and chg is not None:
            out[r['symbol']] = round(chg / prev * 100, 2)
    return out


def fno_list(res, stocks):
    lots, oi = lot_sizes(), oi_change()
    print('F&O lot sizes:', len(lots), 'OI rows:', len(oi))
    px = {s['s']: s for s in stocks}
    out = []
    for sym, lot in lots.items():
        s = px.get(sym)
        if not s:
            continue  # indices (NIFTY, BANKNIFTY...) and symbols not traded today
        it = {'s': sym, 'n': s['n'], 'c': s['c'], 'p': s['p'], 'lot': lot, 'fp': s['c'],
              'oi': oi.get(sym) if oi.get(sym) is None or abs(oi.get(sym)) <= 300 else None,  # a split or bonus multiplies OI: not a real change
              'res': short(res.get(sym))}
        tags = []
        if it['oi'] is not None and abs(it['oi']) >= 5:
            tags.append(f"OI {'+' if it['oi'] >= 0 else '−'}{abs(it['oi']):.1f}%")
        if it['res']:
            tags.append(f"Results {it['res']}")
        if tags:
            it['tags'] = tags
        out.append(it)
    return out


# ---------------- IPOs ----------------
def price_band(r):
    # Current/upcoming lists use issuePrice ("Rs.120 to Rs.127"); past issues use priceRange,
    # and their issuePrice is the final price once fixed ("   222") or "-" before that.
    for k in ('issuePrice', 'priceRange', 'priceBand', 'issuePriceRange'):
        v = r.get(k)
        if v:
            nums = [x for x in str(v).replace('Rs.', ' ').replace('Rs', ' ').replace('to', ' ').replace('-', ' ').split()
                    if x.replace('.', '', 1).isdigit()]
            if len(nums) >= 2:
                return f'₹{nums[0]}–{nums[-1]}'
            if nums:
                return f'₹{nums[0]}'
    return None


def nse_holidays():
    """Trading holidays (dates) from NSE, so allotment and listing days skip them."""
    j = getj(NSE + '/api/holiday-master?type=trading', NSE + '/resources/exchange-communication-holidays')
    out = set()
    for h in ((j or {}).get('CM') or []) if isinstance(j, dict) else []:
        if True:
            d = nse_date((h or {}).get('tradingDate'))
            if d:
                out.add(d)
                if (h or {}).get('description'):
                    HOLNAME[d.isoformat()] = str(h['description']).strip()[:60]
    return out


HOLIDAYS = set()
HOLNAME = {}


def add_workdays(d, n):
    while n > 0:
        d += dt.timedelta(days=1)
        if d.weekday() < 5 and d not in HOLIDAYS:
            n -= 1
    return d


def ipo_detail(sym, series):
    """Registrar and lot size from NSE's issue information page for one issue."""
    if not sym:
        return {}
    j = getj(NSE + '/api/ipo-detail?' + urllib.parse.urlencode({'symbol': sym, 'series': series or 'EQ'}),
             NSE + '/market-data/all-upcoming-issues-ipo')
    out = {k: v for k, v in IX.nse_extra(j).items() if v is not None}
    for x in (((j or {}).get('issueInfo') or {}).get('dataList') or []):
        t, v = str(x.get('title') or '').strip().lower(), str(x.get('value') or '').strip().strip('"').strip()
        if not v:
            continue
        if t == 'name of the registrar':
            out['reg'] = v
        elif t in ('bid lot', 'minimum order quantity') and 'lot' not in out:
            n = ''.join(ch for ch in v.split('Equity')[0].split('equity')[0] if ch.isdigit())
            if n:
                out['lot'] = int(n)
    return out


def ipo_item(r, kind):
    start, end = nse_date(r.get('issueStartDate')), nse_date(r.get('issueEndDate'))
    name = r.get('companyName') or r.get('symbol')
    if not name or not start or not end:
        return None
    kind_s = (str(r.get('series') or '') + ' ' + str(r.get('securityType') or '')).upper()
    sme = 'SME' in kind_s.split() or str(r.get('series', '')).upper() in ('ST', 'SM')
    today = NOW.date()
    # SEBI T+3 timetable: allotment on T+1 and listing on T+3 working days after the issue closes.
    allot, listing = add_workdays(end, 1), add_workdays(end, 3)
    lst = nse_date(r.get('listingDate')) or listing
    if today < start:
        st = 'upcoming'
    elif today <= end:
        st = 'open'
    elif today <= allot:
        # The basis of allotment is finalised late on the allotment day, so it is "out" only after that day.
        st = 'closed'
    elif today < lst or (today == lst and NOW.hour < 10):  # trading starts 10 AM on listing day
        st = 'allot'
    else:
        st = 'listed'
    it = {'id': str(r.get('symbol') or name).lower().replace(' ', '-')[:30], 'n': name, 't': 'SME' if sme else 'MAIN',
          'pr': price_band(r), 'open': short(start), 'close': short(end), 'allot': short(allot), 'list': short(lst),
          'st': st, 'gmp': None, 'reg': None, 'sym': r.get('symbol')}
    # A past issue's issuePrice is the final issue price once it has been fixed.
    ip = fnum(str(r.get('issuePrice') or '').strip()) if kind == 'past' else None
    if ip:
        it['ip'] = ip
    lot = fnum(r.get('minBidQuantity') or r.get('lotSize') or r.get('marketLot'))
    if lot:
        it['lot'] = int(lot)
    # Times subscribed across NSE and BSE together; noOfTime alone counts NSE bids only.
    sub = fnum(r.get('noOfTotalMeantcons')) or fnum(r.get('noOfTime') or r.get('noOfTimesSubscribed') or r.get('subscription'))
    if sub is not None:
        it['sub'] = round(sub, 2)
    lp = fnum(r.get('listingPrice'))
    if lp:
        it['lp'] = lp
    it['_series'] = 'SME' if sme else 'EQ'
    return it


def ipos(old=None):
    global HOLIDAYS
    # NSE circular 22 Dec 2026 (CMTR78111): 2027 weekday holidays, kept even when NSE's holiday API still lists only the current year
    KNOWN = {dt.date.fromisoformat(x) for x in ['2027-01-26', '2027-03-10', '2027-03-22', '2027-03-26', '2027-04-14', '2027-04-15', '2027-04-19', '2027-05-17', '2027-06-16', '2027-10-29']}
    HOLIDAYS = nse_holidays() | KNOWN
    ref = NSE + '/market-data/all-upcoming-issues-ipo'
    rows = []
    for url, kind in ((NSE + '/api/ipo-current-issue', 'cur'),
                      (NSE + '/api/all-upcoming-issues?category=ipo', 'up'),
                      (NSE + '/api/public-past-issues', 'past')):
        j = getj(url, ref)
        data = j if isinstance(j, list) else (j or {}).get('data', [])
        for r in data or []:
            # Debt (NCD) and other non-equity issues are not IPOs.
            stype = str(r.get('securityType') or '').upper()
            if stype and stype not in ('EQUITY', 'SME'):
                continue
            if kind == 'past':
                end = nse_date(r.get('issueEndDate') or r.get('ipoEndDate'))
                if not end or (NOW.date() - end).days > 10:
                    continue
                r.setdefault('issueStartDate', r.get('ipoStartDate'))
                r.setdefault('issueEndDate', r.get('ipoEndDate'))
                r.setdefault('companyName', r.get('company'))
            rows.append((r, kind))
    prev = {i.get('n'): i for i in (old or [])}
    out, seen = [], set()
    if not rows and old:
        # NSE did not answer this run: keep the NSE issues we already have, with today's status from their dates
        print('::warning::NSE IPO lists empty; keeping the last NSE issues')
        for p in old:
            if p.get('src') or not p.get('sym'):
                continue
            try:
                d = {k: IX.ddmon(p.get(k), NOW.date()) for k in ('open', 'close', 'allot', 'list')}
                if not all(d.values()) or (NOW.date() - d['close']).days > 10:
                    continue
                it = dict(p)
                it['st'] = ipo_status(d['open'], d['close'], d['allot'], d['list'])
                out.append(it); seen.add(it['n'])
            except Exception as e:
                print('::warning::keep', p.get('n'), str(e)[:80])
    for r, kind in rows:
        it = ipo_item(r, kind)
        if not it or it['n'] in seen:
            continue
        seen.add(it['n'])
        series = it.pop('_series')
        p = prev.get(it['n']) or {}
        # Registrar and lot come from each issue's own page; reuse what we already have.
        if p.get('reg'):
            it['reg'] = p['reg']
        if p.get('lot') and not it.get('lot'):
            it['lot'] = p['lot']
        for k in ('fv', 'lm', 'itype', 'rhp', 'rmax', 'cat', 'catT', 'cs', 'size', 'fresh', 'ofs', 'retail', 'slug', 'ex'):
            if p.get(k) is not None and it.get(k) is None:
                it[k] = p[k]
        # Official detail: every run while bidding is on (subscription by category moves), once otherwise.
        if it['st'] in ('open',) or not it.get('reg') or not it.get('lot') or 'fv' not in p:
            d = ipo_detail(it.get('sym'), series)
            it['reg'] = it.get('reg') or d.get('reg')
            if d.get('lot') and not it.get('lot'):
                it['lot'] = d['lot']
            for k in ('fv', 'lm', 'itype', 'rhp', 'rmax', 'cat', 'catT', 'cs'):
                if d.get(k) is not None:
                    it[k] = d[k]
            time.sleep(0.3)
        if it['st'] == 'upcoming':
            it.pop('cat', None); it.pop('catT', None); it.pop('cs', None)
        it['seg'] = 'NSE SME' if it['t'] == 'SME' else 'MAIN'
        if it['t'] == 'SME':
            it['ex'] = 'NSE SME'
        for k in ('size', 'fresh', 'ofs', 'retail', 'ex', 'slug', 'gmp', 'gmpU', 'lp', 'ip'):
            if p.get(k) is not None and it.get(k) is None:
                it[k] = p[k]
        if p.get('sub') and it.get('sub') is None and it['st'] != 'upcoming':
            it['sub'] = p['sub']
        out.append(it)
    # NSE drops an issue from "current" the day after it closes but adds it to "past" only later, so for a
    # few days (allotment day included) it is in neither list. Keep it from the last run, status from its dates.
    ids = {i.get('id') for i in out}
    for p in (old or []) if rows else []:
        if p.get('src') or not p.get('sym') or p.get('n') in seen or p.get('id') in ids:
            continue
        try:
            d = {k: IX.ddmon(p.get(k), NOW.date()) for k in ('open', 'close', 'allot', 'list')}
            if not all(d.values()) or (NOW.date() - d['close']).days > 10:
                continue
            it = dict(p)
            it['st'] = ipo_status(d['open'], d['close'], d['allot'], d['list'])
            out.append(it); seen.add(it['n']); ids.add(it.get('id'))
            print('::notice::kept missing NSE issue', p.get('n'), it['st'])
        except Exception as e:
            print('::warning::keep', p.get('n'), str(e)[:80])
    try:
        watch_merge(out, prev)
    except Exception as e:
        print('::warning::IPO extras failed:', str(e)[:200])
    return out


def ipo_status(start, end, allot, lst):
    today = NOW.date()
    if today < start:
        return 'upcoming'
    if today <= end:
        return 'open'
    if today <= allot:
        return 'closed'
    if lst and (today < lst or (today == lst and NOW.hour < 10)):
        return 'allot'
    return 'listed'


def watch_merge(out, prev):
    """GMP for every issue; issue size etc. once per issue; BSE SME issues that NSE does not list."""
    today = NOW.date()
    g, how = IX.gmp_list(get, today)
    print(f'::notice::IPO GMP page: {how}, {len(g)} issues')
    byk = {}
    for x in g:
        byk.setdefault(x['key'], x)
    used, fetched = set(), 0
    try:
        g2, how2 = IX.gmp_list2(get)
    except Exception as e:
        g2, how2 = {}, f'error {e}'
    print(f'::notice::IPO GMP page 2: {len(g2)} issues ({how2})')
    for it in out:
        if it.get('st') in ('open', 'upcoming', 'closed', 'allot'):  # the live page wins when it has the issue
            v = IX.find2(g2, it['n'])
            if v is not None:
                it['gmp'], it['gmpU'] = v, 'live'
    for it in out:
        x = byk.get(IX.key(it['n']))
        if not x:  # same first word, same opening day
            fw = IX.key(it['n']).split(' ')[0]
            x = next((y for y in g if y['key'].split(' ')[0] == fw and short(y['open']) == it.get('open')), None)
        if not x:
            # not on the GMP page any more (older or listed issues): read its own page once for the issue size
            if it.get('size') is None and fetched < 16:
                slug = it.get('slug') or re.sub(r'[^a-z0-9]+', '-', re.sub(r'\b(limited|ltd)\b\.?', '', re.sub(r'\(.*?\)', '', it['n'].lower()))).strip('-')
                d = IX.watch_detail(get, slug, today)
                fetched += 1
                if d.get('size') is not None:
                    it['slug'] = slug
                    for k in ('size', 'fresh', 'ofs', 'retail', 'lot', 'fv', 'lm', 'itype'):
                        if d.get(k) is not None and it.get(k) is None:
                            it[k] = d[k]
                time.sleep(0.4)
            continue
        used.add(x['slug'])
        it['slug'] = x['slug']
        if x['gmp'] is not None and IX.find2(g2, it['n']) is None:
            it['gmp'], it['gmpU'] = x['gmp'], x['upd']
        if fetched < 16 and (it.get('size') is None or not it.get('lot')):
            d = IX.watch_detail(get, x['slug'], today)
            fetched += 1
            for k in ('size', 'fresh', 'ofs', 'retail', 'lot'):
                if d.get(k) is not None and (k != 'lot' or not it.get('lot')):
                    it[k] = d[k]
            if it['t'] == 'MAIN':
                it['ex'] = 'NSE & BSE'
            for k in ('fv', 'lm', 'itype'):
                if it.get(k) is None and d.get(k) is not None:
                    it[k] = d[k]
            time.sleep(0.4)
    L = getattr(IX.gmp_list, 'listed', {})
    for it in out:
        if it.get('close') and not it.get('refund'):
            cd = IX.ddmon(it['close'], today)
            if cd:
                it['refund'] = it['demat'] = short(add_workdays(cd, 2))
        lp = L.get(IX.key(it['n']))
        if lp and it['st'] == 'listed':
            if lp['lp'] and not it.get('lp'):
                it['lp'] = lp['lp']
            if lp['ip'] and not it.get('ip'):
                it['ip'] = lp['ip']
        if it.get('cat') and not any(it['cat'].values()):
            it.pop('cat', None); it.pop('catT', None)
        if it.get('lot') == 0:
            it.pop('lot')
    seen = {IX.key(i['n']) for i in out}
    added = 0
    for x in g:
        if x['slug'] in used or x['key'] in seen or not x['open'] or not x['close']:
            continue
        if (today - x['close']).days > 10:
            continue
        p = prev.get(x['n']) or {}
        d = {}
        if fetched < 22 and (not p.get('lot') or x['open'] <= today <= x['close']):
            d = IX.watch_detail(get, x['slug'], today)
            fetched += 1
            time.sleep(0.4)
        allot = add_workdays(x['close'], 1)  # SEBI T+1 / T+2 / T+3
        lst = d.get('list') if d.get('list') and d['list'] > allot else add_workdays(x['close'], 3)
        pb = d.get('pb') or ([x['hi'], x['hi']] if x['hi'] else None)
        it = {'id': x['slug'][:30], 'n': x['n'], 't': 'MAIN' if x['seg'] == 'MAIN' else 'SME', 'seg': x['seg'],
              'pr': (f"₹{pb[0]:g}" if pb[0] == pb[1] else f"₹{pb[0]:g}–{pb[1]:g}") if pb and pb[1] else None,
              'open': short(x['open']), 'close': short(x['close']), 'allot': short(allot), 'list': short(lst),
              'st': ipo_status(x['open'], x['close'], allot, lst), 'gmp': x['gmp'], 'gmpU': x['upd'],
              'reg': d.get('reg') or p.get('reg'), 'slug': x['slug'], 'src': 'w',
              'ex': d.get('ex') or ('BSE SME' if x['seg'] == 'BSE SME' else 'NSE SME' if x['seg'] == 'NSE SME' else None)}
        for k in ('lot', 'size', 'fresh', 'ofs', 'fv', 'lm', 'itype', 'retail'):
            v = d.get(k) if d.get(k) is not None else p.get(k)
            if v not in (None, 0, 0.0):
                it[k] = v
        it['refund'] = it['demat'] = short(add_workdays(x['close'], 2))
        sub = d.get('sub') if d.get('sub') is not None else p.get('sub')
        if sub is not None and it['st'] != 'upcoming':
            it['sub'] = sub
        out.append({k: v for k, v in it.items() if v is not None})
        added += 1
    print(f'::notice::IPO extras: {sum(1 for i in out if i.get("gmp") is not None)} with GMP, {added} added from GMP list, {fetched} detail pages')


# ---------------- Gold / silver ----------------
DP = 'https://statewisebcast.dpgold.in:7768/VOTSBroadcastStreaming/Services/xml/GetLiveRateByTemplateID/dpgold'


def dp_rates():
    t = get(DP)
    if not t:
        return None
    g = {}
    for line in t.splitlines():
        p = [x.strip() for x in line.split('\t')]
        if len(p) < 5:
            continue
        name = p[2].upper()
        val = fnum(p[4]) or fnum(p[3])  # selling rate, else buying rate
        if not val:
            continue
        if 'GOLD' in name and '999' in name and 'g24' not in g:
            g['g24'] = round(val * 10 if val < 50000 else val, 0)  # per 10 g
        if 'GOLD' in name and ('916' in name or '22K' in name or '22 K' in name) and 'g22' not in g:
            g['g22'] = round(val * 10 if val < 50000 else val, 0)
        if 'SILVER' in name and '1 KG' in name and 's' not in g:
            g['s'] = round(val, 0)  # per kg
    print('gold parsed:', g)
    if 'g24' not in g:
        return None
    if 'g22' not in g:
        g['g22'] = round(g['g24'] * 916 / 999)  # 22K = 91.6% pure (916 hallmark)
    g['src'] = 'dP Gold'
    return g


def fix_day_rate(g, old, now=None):
    """The day's shop rate: worked out once, from the first reading at about 10 AM IST, and kept until the next day.
    Before GST: bullion without its 3% GST plus the usual shop margin (gold 1.5%, silver 8%). 22K is rounded to
    \u20b95 a gram and 24K is 22K x 24/22, the way shop board rates are quoted. Our own estimate, not a copied rate."""
    now = now or dt.datetime.now(IST)
    day = (old or {}).get('day')
    if not g:
        return old
    today = now.date().isoformat()
    if not day or (day['d'] != today and (now.hour, now.minute) >= (9, 50)):
        g22 = 5 * round(g['g24'] / 10 / 1.03 * 1.015 * 22 / 24 / 5)
        day = {'d': today, 'at': now.isoformat(timespec='minutes'), 'g24': round(g22 * 24 / 22), 'g22': g22,
               's': 100 * round(g['s'] / 1.03 * 1.08 / 100) if g.get('s') else None}
    return {**g, 'day': day}


# ---------------- Tomorrow's watch + track record ----------------
def closed_session():
    """Date of the last finished trading session, or None while the market is open.
    GitHub can start a scheduled run hours late (even after midnight), so the check is not
    "is it after 3:30 PM today" but "which session's closing prices does NSE show right now"."""
    d, hm = NOW.date(), (NOW.hour, NOW.minute)
    shut = lambda x: x.weekday() >= 5 or x in HOLIDAYS
    if not shut(d) and (9, 15) <= hm < (15, 30):
        return None                      # session running
    if not shut(d) and hm >= (15, 30):
        return d                         # today's session has closed
    d -= dt.timedelta(days=1)            # before the open, a weekend or a holiday: the previous trading day
    while shut(d):
        d -= dt.timedelta(days=1)
    return d


def ex_tomorrow(nxt):
    """Dividends going ex on the next session: the price opens lower by about the dividend."""
    out = {}
    for idx in ('equities', 'sme'):
        j = getj(NSE + f'/api/corporates-corporateActions?index={idx}&from_date={nxt:%d-%m-%Y}&to_date={nxt:%d-%m-%Y}',
                 NSE + '/companies-listing/corporate-filings-actions')
        for r in j if isinstance(j, list) else []:
            sub = str(r.get('subject') or '').strip()
            m = re.search(r'R[SE]\.?\s*([\d.]+)', sub, re.I)
            if r.get('symbol') and re.search(r'dividend', sub, re.I) and m:
                out[r['symbol']] = out.get(r['symbol'], 0) + float(m.group(1))
    return out


def tomorrow_watch(stocks, res, old_tw):
    """After the close: stocks whose close carries a signal for the NEXT session (research, not advice).
    May rise: closed near the day's high on a real move with heavy volume, or broke out to a 52-week high.
    May fall: closed near the day's low on a real fall with heavy volume, broke to a 52-week low,
    or goes ex-dividend next session (the price opens lower by about the dividend)."""
    sess = closed_session()
    if not sess or len(stocks) < 200:
        return old_tw
    nxt = sess + dt.timedelta(days=1)
    while nxt.weekday() >= 5 or nxt in HOLIDAYS:
        nxt += dt.timedelta(days=1)
    try:
        exd = ex_tomorrow(nxt)
    except Exception as e:
        print('ex-dividend lookup failed', e); exd = {}
    big = [s for s in stocks if (s.get('mc') or 0) >= 1000]
    day = f"{sess.day} {sess:%b}"

    def facts(s):
        d = DAY.get(s['s']) or {}
        h, l, c = d.get('h'), d.get('l'), s['c']
        clv = (c - l) / (h - l) if h and l and h > l else None
        av = d.get('av') or d.get('av10')
        vr = d['v'] / av if d.get('v') and av else None
        return clv, vr, d.get('hi52'), d.get('lo52')

    up, dn = [], []
    for s in big:
        clv, vr, hi, lo = facts(s)
        p, c, why, sc = s['p'], s['c'], [], 0.0
        if 1.5 <= p <= 15:
            if clv is not None and clv >= 0.8:
                sc += 2; why.append("closed near the day's high")
            if vr and vr >= 1.5:
                sc += min(vr, 5) * 0.8; why.append(f'{vr:.1f}× its usual volume')
            if hi and c >= hi * 0.995:
                sc += 2; why.append('at a new 52-week high')
            if sc >= 3:
                sc += min(p, 8) / 2
                r = res.get(s['s'])
                if r:
                    why.append(f'results on {short(r)}')
                up.append((sc, s, f"Up {p:.2f}% on {day}, " + ', '.join(why),
                           'Breakout' if hi and c >= hi * 0.995 else 'Volume surge' if vr and vr >= 2 else 'Strong close'))
        why, sc = [], 0.0
        if -15 <= p <= -1.5:
            if clv is not None and clv <= 0.2:
                sc += 2; why.append("closed near the day's low")
            if vr and vr >= 1.5:
                sc += min(vr, 5) * 0.8; why.append(f'{vr:.1f}× its usual volume')
            if lo and c <= lo * 1.005:
                sc += 2; why.append('at a new 52-week low')
            if sc >= 3:
                sc += min(-p, 8) / 2
                dn.append((sc, s, f"Down {abs(p):.2f}% on {day}, " + ', '.join(why),
                           'Breakdown' if lo and c <= lo * 1.005 else 'Volume surge' if vr and vr >= 2 else 'Weak close'))
    for s in big:
        dv = exd.get(s['s'])
        if dv and s['c'] and dv / s['c'] >= 0.01 and not any(x[1]['s'] == s['s'] for x in dn):
            dn.append((5 + dv / s['c'] * 100, s, f"Goes ex-dividend on {nxt.day} {nxt:%b}: ₹{dv:g} a share ({dv / s['c'] * 100:.1f}% of the price) comes off at the open", 'Ex-dividend'))

    def item(t):
        sc, s, why, tag = t
        it = {'s': s['s'], 'n': s['n'], 'c': s['c'], 'p': s['p'], 'why': why[0].upper() + why[1:] + '.', 'tag': tag, 'sc': round(sc, 1)}
        if s.get('sec'):
            it['sec'] = s['sec']
        return it
    up = [item(t) for t in sorted(up, key=lambda t: -t[0])[:15]]
    dn = [item(t) for t in sorted(dn, key=lambda t: -t[0])[:15]]
    print('tomorrow watch:', len(up), 'may rise,', len(dn), 'may fall; ex-dividend next session:', len(exd))
    return {'t': NOW.astimezone(dt.timezone.utc).isoformat(timespec='seconds'), 'd': sess.isoformat(), 'nx': nxt.isoformat(),
            'up': up, 'dn': dn}


def track_record(stocks, tw):
    """Score the previous session's list against today's close, once per trading day."""
    try:
        tr = json.load(open(TRACK))
    except Exception:
        tr = {'hit': 0, 'tot': 0, 'scored': [], 'pending': None}
    sess = closed_session()
    after_close = sess is not None
    today = sess.isoformat() if sess else NOW.date().isoformat()
    pend = tr.get('pending')
    if after_close and pend and pend.get('d') != today and pend['d'] not in tr['scored'] and len(stocks) > 200:
        px = {s['s']: s['p'] for s in stocks}
        for sym in pend.get('up', []):
            if sym in px:
                tr['tot'] += 1
                tr['hit'] += px[sym] > 0
        for sym in pend.get('dn', []):
            if sym in px:
                tr['tot'] += 1
                tr['hit'] += px[sym] < 0
        tr['scored'] = (tr['scored'] + [pend['d']])[-30:]
    if tw and tw.get('d') == today:
        tr['pending'] = {'d': today, 'up': [x['s'] for x in tw['up']], 'dn': [x['s'] for x in tw['dn']]}
    json.dump(tr, open(TRACK, 'w'), separators=(',', ':'))
    return {'hit': int(tr['hit']), 'tot': int(tr['tot'])}


def main():
    old = {}
    try:
        old = json.load(open(OUT))
    except Exception:
        pass
    if old.get('sample'):
        old = {}  # never carry demo figures forward
    data = {'t': dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')}
    data['idx'] = indices() or old.get('idx', {})
    data['cues'] = pct_list(CUES) or old.get('cues', [])
    data['sectors'] = pct_list(SECT) or old.get('sectors', [])
    st = nse_stocks()
    data['stocks'] = st if len(st) > 200 else old.get('stocks', [])
    SYMS[:] = [x['s'] for x in data['stocks']]
    try:
        cl = official_close(data['stocks'])
        if cl:
            data['cl'] = cl  # prices are NSE's official closing prices for this date
    except Exception as e:
        print('official close failed', e)
    try:
        day_ranges()
    except Exception as e:
        print('day ranges failed', e)
    res = results_due()
    data['fno'] = fno_list(res, data['stocks']) or old.get('fno', [])
    try:
        market_events()
    except Exception as e:
        print('market events', e)
    try:
        L = lot_sizes()
        data['ixlot'] = {k: L[k] for k in ('NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'NIFTYNXT50') if L.get(k)} or old.get('ixlot', {})
    except Exception as e:
        print('ixlot', e)
        data['ixlot'] = old.get('ixlot', {})
    data['ipos'] = ipos(old.get('ipos')) or old.get('ipos', [])
    # NSE trading holidays ahead, so the app and the alert worker know the market stays shut on them
    hol = sorted(d.isoformat() for d in HOLIDAYS if -10 <= (d - NOW.date()).days <= 400)
    data['hol'] = hol if HOLIDAYS else old.get('hol', [])
    data['holn'] = {k: HOLNAME[k] for k in hol if k in HOLNAME} if HOLIDAYS else old.get('holn', {})
    try:
        reg_ids(data['ipos'], old.get('ipos'))
        nse_listing(data['ipos'])
        listing_prices(data['ipos'])
    except Exception as e:
        print('registrar ids failed', e)
    data['gold'] = fix_day_rate(dp_rates(), old.get('gold'))
    tw = tomorrow_watch(data['stocks'], res, old.get('tw'))
    if tw:
        tw['rec'] = track_record(data['stocks'], tw)
        data['tw'] = tw
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(data, open(OUT, 'w'), separators=(',', ':'), ensure_ascii=False)
    print('idx', list(data['idx']), 'cues', len(data['cues']), 'sectors', len(data['sectors']),
          'stocks', len(data['stocks']), 'fno', len(data['fno']), 'ipos', len(data['ipos']),
          'gold', bool(data['gold']), 'tw', bool(data.get('tw')), flush=True)
    # last, after the main data is saved: NSE's option pages are sometimes very slow and must not hold back the rest
    try:
        ist = dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=5, minutes=30)
        option_chains(data['fno'], ist.weekday() < 5 and (9, 15) <= (ist.hour, ist.minute) <= (15, 30))
    except Exception as e:
        print('option chains', e)


if __name__ == '__main__':
    main()
