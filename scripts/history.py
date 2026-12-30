#!/usr/bin/env python3
"""Price history for every stock's chart, plus company figures and website domains (for logos).

Writes into the folder given as the first argument (the checked-out `hist` branch):
  i/SYM.json   last 5 sessions, 15-minute closes      {t:[...], c:[...]}          (mode intra, every run)
  d/SYM.json   1 year daily, 5 years weekly, all-time monthly  {y:{t,c}, w:{t,c}, m:{t,c}}  (mode daily)
  f/SYM.json   company figures and about              (mode info, a share of stocks per night)
  dom.json     {SYM: 'company-site.com'} for logos     (mode info)
Source: Yahoo Finance. Only real figures are written; a stock that fails is simply skipped.
"""
import csv, datetime, io, json, os, re, sys, time, urllib.request, urllib.parse, http.cookiejar
from concurrent.futures import ThreadPoolExecutor

OUT = sys.argv[1]
MODES = set(sys.argv[2].split(','))
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36'
CJ = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CJ))


def get(url, tries=3, timeout=25):
    for k in range(tries):
        try:
            with OPENER.open(urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'}), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if k == tries - 1:
                return None
            time.sleep(1.5 * (k + 1))


def getj(url):
    b = get(url)
    try:
        return json.loads(b) if b else None
    except Exception:
        return None


def syms():
    d = json.load(open('data/live.json'))
    return [s['s'] for s in d['stocks']]


def clean(ts, cs, nd=2):
    t, c = [], []
    for a, b in zip(ts or [], cs or []):
        if a is not None and b is not None:
            t.append(int(a)); c.append(round(float(b), nd))
    return t, c


def chart_one(sym, rng, itv):
    j = getj(f'https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}.NS?range={rng}&interval={itv}&includePrePost=false')
    try:
        r = j['chart']['result'][0]
        return clean(r.get('timestamp'), r['indicators']['quote'][0]['close'])
    except Exception:
        return None


def spark(batch, rng, itv):
    """Many symbols in one request. Returns {SYM: (t, c)}; missing ones fall back to one-by-one."""
    q = ','.join(s + '.NS' for s in batch)
    out = {}
    j = getj(f'https://query1.finance.yahoo.com/v7/finance/spark?symbols={urllib.parse.quote(q, safe=",")}&range={rng}&interval={itv}')
    try:
        if j and 'spark' in j:
            for r in j['spark']['result']:
                sym = r['symbol'][:-3]
                resp = r['response'][0]
                out[sym] = clean(resp.get('timestamp'), resp['indicators']['quote'][0]['close'])
        elif j:
            for k, r in j.items():
                if isinstance(r, dict) and 'timestamp' in r:
                    out[k[:-3]] = clean(r['timestamp'], r.get('close'))
    except Exception:
        pass
    for s in batch:
        if s not in out or not out[s][0]:
            v = chart_one(s, rng, itv)
            if v and v[0]:
                out[s] = v
    return out


def run_spark(all_syms, rng, itv, workers=6):
    res = {}
    batches = [all_syms[i:i + 20] for i in range(0, len(all_syms), 20)]
    with ThreadPoolExecutor(workers) as ex:
        for r in ex.map(lambda b: spark(b, rng, itv), batches):
            res.update(r)
    return res


def save(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    s = json.dumps(obj, separators=(',', ':'))
    try:
        if open(path).read() == s:
            return
    except Exception:
        pass
    open(path, 'w').write(s)


def intra(S):
    r = run_spark(S, '5d', '15m')
    n = 0
    for s, (t, c) in r.items():
        if len(t) > 2:
            save(f'{OUT}/i/{s}.json', {'t': t, 'c': c}); n += 1
    print('intraday', n, 'of', len(S))
    nse_intra([s for s in S if s not in r or len(r[s][0]) <= 2])


# ---- today's chart for stocks Yahoo lacks (SME, new listings): NSE's own intraday prices ----
def nse_get(url, ref):
    try:
        with OPENER.open(urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/json,text/plain,*/*',
                                                               'Accept-Language': 'en-US,en;q=0.9', 'Referer': ref}), timeout=20) as r:
            return json.loads(r.read())
    except Exception:
        return None


def nse_points(sym):
    """[(unix seconds, price)] for today, trying the series a symbol may trade in."""
    for ser in ('SM', 'EQ', 'ST', 'BE', 'BZ'):
        key = urllib.parse.quote(f'{sym}{ser}N')
        for url in (f'https://www.nseindia.com/api/chart-databyindex?index={key}',
                    f'https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolChartData&symbol={key}&days=1D'):
            j = nse_get(url, f'https://www.nseindia.com/get-quotes/equity?symbol={urllib.parse.quote(sym)}')
            g = (j or {}).get('grapthData') or ((j or {}).get('data') or {}).get('grapthData') if isinstance(j, dict) else None
            pts = []
            for x in g or []:
                try:
                    t, c = float(x[0]), float(x[1])
                    if c > 0:
                        pts.append((t / 1000 if t > 1e11 else t, c))
                except Exception:
                    pass
            if len(pts) > 1:
                # NSE writes IST clock time as if it were UTC: a session that "opens" at 08:00 UTC or later is IST
                if datetime.datetime.fromtimestamp(pts[0][0], datetime.timezone.utc).hour >= 8:
                    pts = [(t - 19800, c) for t, c in pts]
                return pts
    return []


def nse_intra(missing):
    if not missing:
        return
    get('https://www.nseindia.com/')
    get('https://www.nseindia.com/market-data/live-equity-market')
    ist = lambda t: datetime.datetime.fromtimestamp(t + 19800, datetime.timezone.utc).date()
    def one(s):
        pts = nse_points(s)
        if not pts:
            return 0
        day = ist(pts[-1][0])
        b = {}
        for t, c in pts:
            if ist(t) == day:
                b[int(t // 900) * 900] = c  # 15-minute closes, like the Yahoo charts
        last_t = int(pts[-1][0])
        b[max(b)] = pts[-1][1]
        today = sorted(b.items())
        prev = []
        try:
            o = json.load(open(f'{OUT}/i/{s}.json'))
            prev = [(t, c) for t, c in zip(o['t'], o['c']) if ist(t) < day]
        except Exception:
            pass
        if not prev:  # first time: earlier days of the week as their closing prices, from the daily history
            try:
                y = json.load(open(f'{OUT}/d/{s}.json'))['y']
                for t, c in zip(y['t'], y['c']):
                    if ist(t) < day:
                        d = ist(t)
                        prev.append((int(datetime.datetime(d.year, d.month, d.day, 10, 0, tzinfo=datetime.timezone.utc).timestamp()), c))
            except Exception:
                pass
        days = sorted({ist(t) for t, _ in prev})[-4:]
        rows = [(t, c) for t, c in prev if ist(t) in days] + today
        if len(rows) < 2:
            return 0
        save(f'{OUT}/i/{s}.json', {'src': 'nse', 't': [t for t, _ in rows], 'c': [c for _, c in rows]})
        return 1
    with ThreadPoolExecutor(4) as ex:
        n = sum(ex.map(one, missing))
    print('NSE intraday', n, 'of', len(missing))


def daily(S):
    y = run_spark(S, '1y', '1d')
    w = run_spark(S, '5y', '1wk')
    m = run_spark(S, 'max', '1mo')
    n = 0
    for s in S:
        o = {}
        for k, src in (('y', y), ('w', w), ('m', m)):
            if s in src and len(src[s][0]) > 1:
                o[k] = {'t': src[s][0], 'c': src[s][1]}
        if o:
            save(f'{OUT}/d/{s}.json', o); n += 1
    print('daily', n, 'of', len(S))
    nse_daily([s for s in S if s not in y or len(y[s][0]) < 2])


# ---- stocks Yahoo Finance doesn't carry (SME issues, new listings): daily candles from NSE's own bhavcopy files ----
def bhav(day):
    """{SYMBOL: (o, h, l, c, v)} for one trading day, main board and SME."""
    out = {}
    for url in (f'https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{day:%d%m%Y}.csv',
                f'https://nsearchives.nseindia.com/archives/sme/bhavcopy/sme{day:%d%m%y}.csv'):
        b = get(url, tries=2, timeout=20)
        if not b or b[:1] == b'<':
            continue
        rows = list(csv.reader(io.StringIO(b.decode('utf-8', 'ignore'))))
        if not rows:
            continue
        h = [x.strip().upper() for x in rows[0]]
        def col(*names):
            for nm in names:
                if nm in h:
                    return h.index(nm)
            return None
        cs, cr, co, ch, cl, cc, cv = (col('SYMBOL'), col('SERIES'), col('OPEN_PRICE', 'OPEN'), col('HIGH_PRICE', 'HIGH'),
                                      col('LOW_PRICE', 'LOW'), col('CLOSE_PRICE', 'CLOSE'), col('TTL_TRD_QNTY', 'TOTTRDQTY', 'TOTAL_TRADED_QUANTITY'))
        if None in (cs, cc):
            continue
        for r in rows[1:]:
            try:
                if cr is not None and r[cr].strip() not in ('EQ', 'BE', 'BZ', 'SM', 'ST', 'IV', 'RR'):
                    continue
                f = lambda k: float(r[k].strip()) if k is not None and r[k].strip() not in ('', '-') else None
                c = f(cc)
                if c:
                    out[r[cs].strip()] = (f(co) or c, f(ch) or c, f(cl) or c, c, int(f(cv) or 0))
            except Exception:
                pass
    return out


def nse_daily(missing):
    if not missing:
        return
    have, need_from = {}, None
    today = datetime.date.today()
    for s in missing:
        try:
            o = json.load(open(f'{OUT}/d/{s}.json'))
            if o.get('src') == 'nse' and o['y']['t']:
                have[s] = o['y']
                last = datetime.date.fromtimestamp(o['y']['t'][-1])
                need_from = min(need_from or last, last)
                continue
        except Exception:
            pass
        need_from = today - datetime.timedelta(days=370)
    if need_from is None:
        need_from = today - datetime.timedelta(days=370)
    days = [need_from + datetime.timedelta(days=k) for k in range(1, (today - need_from).days + 1)]
    days = [d for d in days if d.weekday() < 5]
    print(f'NSE bhavcopy for {len(missing)} stocks Yahoo lacks, {len(days)} days')
    got = {}
    for d in days:
        b = bhav(d)
        if b:
            ts = int(datetime.datetime(d.year, d.month, d.day, 4, 0, tzinfo=datetime.timezone.utc).timestamp())
            for s in missing:
                if s in b:
                    got.setdefault(s, []).append((ts,) + b[s])
        time.sleep(0.25)
    n = 0
    for s in missing:
        rows = {}
        if s in have:
            y = have[s]
            for k, t in enumerate(y['t']):
                rows[t] = (t, y.get('o', y['c'])[k], y.get('h', y['c'])[k], y.get('l', y['c'])[k], y['c'][k], (y.get('v') or [0] * len(y['t']))[k])
        for r in got.get(s, []):
            rows[r[0]] = r
        R = sorted(rows.values())[-260:]
        if len(R) < 2:
            continue
        y = {'t': [r[0] for r in R], 'o': [r[1] for r in R], 'h': [r[2] for r in R], 'l': [r[3] for r in R], 'c': [r[4] for r in R], 'v': [r[5] for r in R]}
        wk = {}
        for k, t in enumerate(y['t']):
            wk[datetime.date.fromtimestamp(t).isocalendar()[:2]] = k
        W = sorted(wk.values())
        save(f'{OUT}/d/{s}.json', {'src': 'nse', 'y': y, 'w': {'t': [y['t'][k] for k in W], 'c': [y['c'][k] for k in W]}, 'm': {'t': [y['t'][k] for k in W], 'c': [y['c'][k] for k in W]}})
        n += 1
    print('NSE daily', n, 'of', len(missing))


# ---- company figures NSE publishes, for stocks Yahoo Finance has little or nothing on (SME, new listings) ----
def nse_fund_one(sym):
    for ser in ('SM', 'EQ', 'ST', 'BE', 'BZ'):
        j = nse_get(f'https://www.nseindia.com/api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series={ser}&symbol={urllib.parse.quote(sym)}',
                    f'https://www.nseindia.com/get-quotes/equity?symbol={urllib.parse.quote(sym)}')
        try:
            e = j['equityResponse'][0]
        except Exception:
            continue
        md, ti, pi, si = (e.get(k) or {} for k in ('metaData', 'tradeInfo', 'priceInfo', 'secInfo'))
        if not md.get('symbol'):
            continue
        num = lambda v: (lambda x: x if x and x == x else None)(fnum(v))
        pe, c = num(si.get('pdSymbolPe')), num(md.get('closePrice')) or num(md.get('lastPrice')) or num(ti.get('lastPrice'))
        day = lambda v: (str(v or '').split(' ')[0] or None)
        o = {'name': md.get('companyName'), 'mcap': num(ti.get('totalMarketCap')), 'pe': pe if pe and pe > 0 else None,
             'eps': round(c / pe, 2) if c and pe and pe > 0 else None, 'ipe': num(si.get('pdSectorPe')),
             'hi52': num(pi.get('yearHigh')), 'lo52': num(pi.get('yearLow')),
             'sector': si.get('sector') if si.get('sector') not in (None, '-', '') else si.get('macro'),
             'industry': si.get('basicIndustry') if si.get('basicIndustry') not in (None, '-', '') else si.get('industryInfo'),
             'listD': day(si.get('listingDate')), 'issueP': num(si.get('issuedPrice')), 'lot': num(ti.get('marketLot')),
             'ffmc': num(ti.get('ffmc')), 'deliv': num(ti.get('deliveryToTradedQuantity')), 'shares': num(ti.get('issuedSize')),
             'board': si.get('boardStatus'), 'idx': si.get('index') if si.get('index') not in (None, '-', '') else None}
        return {k: v for k, v in o.items() if v not in (None, '', '-')}
    return None


def fnum(v):
    try:
        return float(str(v).replace(',', '')) if v not in (None, '', '-') else None
    except Exception:
        return None


def nse_fund(S):
    """Fill gaps in f/SYM.json from NSE's quote data; Yahoo's figures are kept where it has them."""
    todo = []
    for s in S:
        try:
            o = json.load(open(f'{OUT}/f/{s}.json'))
        except Exception:
            o = {}
        if not o.get('pe') or not o.get('industry') or o.get('nseAt'):
            todo.append((s, o))
    if not todo:
        open('fin_left.txt', 'w').write('0')
        return
    get('https://www.nseindia.com/')
    get('https://www.nseindia.com/market-data/live-equity-market')
    def one(a):
        s, o = a
        n = nse_fund_one(s)
        if not n:
            return 0
        m = dict(o)
        for k, v in n.items():
            if m.get(k) in (None, '', 0) or k in ('listD', 'issueP', 'lot', 'ffmc', 'deliv', 'shares', 'board', 'idx') or m.get('nseAt'):
                m[k] = v
        m['nseAt'] = int(time.time()); m.setdefault('at', m['nseAt'])
        save(f'{OUT}/f/{s}.json', m)
        return 1
    with ThreadPoolExecutor(4) as ex:
        n = sum(ex.map(one, todo))
    print('NSE company figures', n, 'of', len(todo))


# ---- corporate events (dividends, bonus, splits, rights, results meetings) from NSE, for every stock ----
def nse_rows(path, frm, to):
    out = []
    for idx in ('equities', 'sme'):
        j = nse_get(f'https://www.nseindia.com/api/{path}?index={idx}&from_date={frm:%d-%m-%Y}&to_date={to:%d-%m-%Y}',
                    'https://www.nseindia.com/companies-listing/corporate-filings-actions')
        if isinstance(j, dict):
            j = j.get('data')
        out += j if isinstance(j, list) else []
    return out


def ymd(v):
    for f in ('%d-%b-%Y', '%d-%b-%Y %H:%M:%S'):
        try:
            return datetime.datetime.strptime(str(v).strip(), f).strftime('%Y-%m-%d')
        except Exception:
            pass
    return None


def events(S):
    get('https://www.nseindia.com/')
    get('https://www.nseindia.com/companies-listing/corporate-filings-actions')
    today = datetime.date.today()
    A, M = {}, {}
    for y in range(2008, today.year + 2):
        for r in nse_rows('corporates-corporateActions', datetime.date(y, 1, 1), datetime.date(y, 12, 31)):
            d, sub = ymd(r.get('exDate')), re.sub(r'\s+', ' ', str(r.get('subject') or '')).strip()
            if r.get('symbol') and d and sub:
                A.setdefault(r['symbol'], {})[(d, sub.lower())] = [d, sub, ymd(r.get('recDate'))]
        time.sleep(0.3)
    for y in range(today.year - 4, today.year + 2):
        for h in ((1, 6), (7, 12)):
            a = datetime.date(y, h[0], 1)
            b = datetime.date(y, h[1], 30 if h[1] == 6 else 31)
            for r in nse_rows('corporate-board-meetings', a, b):
                d, pu, de = ymd(r.get('bm_date')), str(r.get('bm_purpose') or '').strip(), str(r.get('bm_desc') or '').strip()
                if len(pu) > 60 and len(de) < 60:
                    pu, de = de, pu
                if not (r.get('bm_symbol') and d and pu) or pu.lower() == 'board meeting intimation':
                    continue
                M.setdefault(r['bm_symbol'], {})[d] = [d, pu, de[:400]]
            time.sleep(0.3)
    n = 0
    for s in S:
        a = sorted(A.get(s, {}).values(), reverse=True)
        m = sorted(M.get(s, {}).values(), reverse=True)
        if a or m:
            save(f'{OUT}/ev/{s}.json', {'a': a, 'm': m}); n += 1
    print('events for', n, 'stocks;', sum(map(len, A.values())), 'actions,', sum(map(len, M.values())), 'meetings')


# ---- revenue and profit from the results companies file with NSE (XBRL), for stocks Yahoo has none for ----
def xbrl_vals(url):
    """[(end, days, revenue, profit)] for each whole-company period in one results file (old and SEBI integrated formats)."""
    b = get(url, tries=2, timeout=25)
    if not b:
        return []
    t = b.decode('utf-8', 'ignore')
    ctx = {}
    for m in re.finditer(r'<xbrli:context id="([^"]+)">([\s\S]*?)</xbrli:context>', t):
        if 'scenario' in m.group(2):
            continue
        a = re.search(r'<xbrli:startDate>([^<]+)', m.group(2)); e = re.search(r'<xbrli:endDate>([^<]+)', m.group(2))
        if a and e:
            ctx[m.group(1)] = (e.group(1).strip(), (datetime.date.fromisoformat(e.group(1).strip()) - datetime.date.fromisoformat(a.group(1).strip())).days)
    def vals(name):
        out = {}
        for m in re.finditer(rf'<in-[a-z-]+:{name}\b[^>]*contextRef="([^"]+)"[^>]*>([^<]+)<', t):
            if m.group(1) in ctx:
                try:
                    out[ctx[m.group(1)]] = float(m.group(2))
                except ValueError:
                    pass
        return out
    rv = vals('RevenueFromOperations') or vals('Income')  # banks report total income
    pf = vals('ProfitLossForThePeriod') or vals('ProfitLossForPeriod') or vals('ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates')
    eps = vals('BasicEarningsLossPerShareFromContinuingAndDiscontinuedOperations') or vals('BasicEarningsLossPerShareFromContinuingOperations')
    # net worth = share capital + other equity (reserves), as reported for the period end
    cap = vals('PaidUpValueOfEquityShareCapital') or vals('EquityShareCapital')
    oth = vals('ReservesExcludingRevaluationReserves') or vals('OtherEquity')
    inst = {}
    for m in re.finditer(r'<xbrli:context id="([^"]+)">([\s\S]*?)</xbrli:context>', t):
        if 'scenario' in m.group(2):
            continue
        i_ = re.search(r'<xbrli:instant>([^<]+)', m.group(2))
        if i_:
            inst[m.group(1)] = i_.group(1).strip()
    def ivals(name):
        out = {}
        for m in re.finditer(rf'<in-[a-z-]+:{name}\b[^>]*contextRef="([^"]+)"[^>]*>([^<]+)<', t):
            if m.group(1) in inst:
                try:
                    out[inst[m.group(1)]] = float(m.group(2))
                except ValueError:
                    pass
        return out
    icap, ioth = ivals('EquityShareCapital'), ivals('OtherEquity')
    nw_at = {d: icap.get(d, 0) + ioth[d] for d in ioth}
    res = []
    for k, v in rv.items():
        nw = nw_at.get(k[0])
        if nw is None and k in oth and oth[k]:
            nw = oth[k] + (cap.get(k) or 0)
        res.append((k[0], k[1], v, pf.get(k), nw, eps.get(k)))
    return res


def nse_fin(S, budget=float(os.environ.get('FIN_BUDGET', '1500'))):
    todo = []
    for s in S:
        try:
            o = json.load(open(f'{OUT}/f/{s}.json'))
        except Exception:
            continue
        if o.get('finV') != 4 or time.time() - o.get('finAt', 0) > 6 * 86400:
            todo.append((o.get('finV') == 4, o.get('finAt', 0), -(o.get('mcap') or 0), s, o))
    todo.sort(key=lambda t: (t[0], t[2] if not t[0] else t[1]))  # not yet on this version: biggest first; then oldest refresh
    todo = [(a, s, o) for _, a, _, s, o in todo]
    if not todo:
        return
    get('https://www.nseindia.com/')
    get('https://www.nseindia.com/companies-listing/corporate-filings-financial-results')
    start, n = time.time(), 0
    def one(a):
        _, s, o = a
        sme = o.get('board') == 'SME'
        rows = []
        for per in (('Half-Yearly', 'Annual') if sme else ('Quarterly', 'Annual')):
            j = nse_get(f'https://www.nseindia.com/api/corporates-financial-results?index={"sme" if sme else "equities"}&symbol={urllib.parse.quote(s)}&period={per}',
                        'https://www.nseindia.com/companies-listing/corporate-filings-financial-results')
            for r in j if isinstance(j, list) else []:
                if r.get('xbrl') and str(r.get('xbrl')).endswith('.xml'):
                    rows.append((per, r.get('toDate'), r.get('consolidated') == 'Consolidated', r['xbrl']))
        ji = nse_get(f'https://www.nseindia.com/api/integrated-filing-results?index={"sme" if sme else "equities"}&symbol={urllib.parse.quote(s)}&period_ended=all&type=Integrated%20Filing-%20Financials',
                     'https://www.nseindia.com/companies-listing/corporate-integrated-filing')
        for r in (ji or {}).get('data') or [] if isinstance(ji, dict) else []:
            if r.get('xbrl') and str(r['xbrl']).endswith('.xml') and r.get('qe_Date'):
                rows.append(('I', datetime.datetime.strptime(r['qe_Date'], '%d-%b-%Y').strftime('%d-%b-%Y'), r.get('consolidated') == 'Consolidated', r['xbrl']))
        pick = {}
        for per, to, cons, x in rows:  # one filing per period end: consolidated when there is one
            k = (per, to)
            if k not in pick or (cons and not pick[k][0]):
                pick[k] = (cons, x)
        q, y = {}, {}
        ends = sorted({to for (_, to) in pick}, key=lambda d: datetime.datetime.strptime(d, '%d-%b-%Y'))[-9:]
        done = set()
        for (per, to), (cons, x) in sorted(pick.items(), key=lambda kv: (datetime.datetime.strptime(kv[0][1], '%d-%b-%Y'), kv[0][0] != 'I')):
            if to not in ends or to in done:
                continue
            got = xbrl_vals(x)
            if not got:
                continue
            done.add(to)
            for end, days, rv, pf, nw, eps in got:
                if 100 < days < 300 and not (sme and days <= 190):
                    continue  # year-to-date (6 or 9 months), not one quarter
                D_ = y if days >= 300 else q
                if end not in D_ or days < D_[end]['days']:  # the shortest period for that end: the quarter (or half), not year-to-date
                    D_[end] = {'end': end, 'rev': rv, 'pat': pf, 'nw': nw, 'eps': eps, 'days': days, 'c': 1 if cons else 0}
                if nw and end in y and not y[end].get('nw'):
                    y[end]['nw'] = nw
        q, y = list(q.values()), list(y.values())
        # a quarter far above all the others is a year-to-date total filed under a quarter's dates: drop it
        rv = [v['rev'] for v in q if v.get('rev')]
        if len(rv) >= 4:
            def _med(a):
                a = sorted(a)
                return a[len(a) // 2]
            def _big(x):
                o = list(rv)
                o.remove(x)
                return x > 2.2 * _med(o)
            q = [v for v in q if not (v.get('rev') and _big(v['rev']))]
        ser = lambda L, k, n: [[v['end'], v[k]] for v in sorted(L, key=lambda v: v['end']) if v.get(k) is not None][-n:] or None
        fin = {'qr': ser(q, 'rev', 8), 'qp': ser(q, 'pat', 8), 'qe': ser(q, 'eps', 8), 'yr': ser(y, 'rev', 5), 'yp': ser(y, 'pat', 5), 'yn': ser(y, 'nw', 5), 'ye': ser(y, 'eps', 5)}
        fin = {k: v for k, v in fin.items() if v}
        if any(v.get('c') for v in q + y):
            fin['cons'] = 1
        o = dict(o); o['finAt'] = int(time.time()); o['finV'] = 4
        if fin.get('qr') or fin.get('yr'):
            if sme:
                fin['h'] = 1  # half-yearly, not quarterly
            o['fin'], o['finSrc'] = fin, 'nse'
        save(f'{OUT}/f/{s}.json', o)
        return 1 if (fin.get('qr') or fin.get('yr')) else 0
    def safe_one(a):
        try:
            return one(a)
        except Exception as e:  # mark it tried, so one bad filing never blocks the queue
            print('fin', a[1], e)
            o = dict(a[2]); o['finAt'] = int(time.time()); o['finV'] = 4
            save(f'{OUT}/f/{a[1]}.json', o)
            return 0
    done_n = [0]
    for i in range(0, len(todo), 8):
        if time.time() - start > budget:
            break
        with ThreadPoolExecutor(4) as ex:
            n += sum(ex.map(safe_one, todo[i:i + 8]))
        done_n[0] = i + 8
    left = max(0, len(todo) - done_n[0])
    print('NSE results figures for', n, 'stocks;', len(todo), 'to do,', left, 'left for the next run')
    open('fin_left.txt', 'w').write(str(left))


def crumb():
    get('https://fc.yahoo.com/')
    c = get('https://query2.finance.yahoo.com/v1/test/getcrumb')
    return c.decode().strip() if c else ''


def raw(x):
    if isinstance(x, dict):
        return x.get('raw')
    return x


def info_one(sym, cr):
    mods = 'price,summaryDetail,defaultKeyStatistics,financialData,assetProfile,majorHoldersBreakdown,calendarEvents,incomeStatementHistoryQuarterly,incomeStatementHistory'
    j = getj(f'https://query2.finance.yahoo.com/v10/finance/quoteSummary/{urllib.parse.quote(sym)}.NS?modules={mods}&crumb={urllib.parse.quote(cr)}')
    try:
        r = j['quoteSummary']['result'][0]
    except Exception:
        return None
    pr, sd, ks, fd, ap, mh, ce = (r.get(k) or {} for k in ('price', 'summaryDetail', 'defaultKeyStatistics', 'financialData', 'assetProfile', 'majorHoldersBreakdown', 'calendarEvents'))
    pct = lambda v: round(v * 100, 2) if isinstance(v, (int, float)) else None
    o = {
        'name': pr.get('longName') or pr.get('shortName'),
        'mcap': raw(pr.get('marketCap')), 'pe': raw(sd.get('trailingPE')), 'fpe': raw(sd.get('forwardPE')),
        'pb': raw(ks.get('priceToBook')), 'eps': raw(ks.get('trailingEps')), 'bv': raw(ks.get('bookValue')),
        'dy': pct(raw(sd.get('dividendYield'))), 'beta': raw(sd.get('beta')) or raw(ks.get('beta')),
        'roe': pct(raw(fd.get('returnOnEquity'))), 'de': raw(fd.get('debtToEquity')),
        'rev': raw(fd.get('totalRevenue')), 'profitM': pct(raw(fd.get('profitMargins'))),
        'revG': pct(raw(fd.get('revenueGrowth'))), 'earnG': pct(raw(fd.get('earningsGrowth'))),
        'hi52': raw(sd.get('fiftyTwoWeekHigh')), 'lo52': raw(sd.get('fiftyTwoWeekLow')),
        'avgVol': raw(sd.get('averageVolume')),
        'sector': ap.get('sector'), 'industry': ap.get('industry'), 'about': (ap.get('longBusinessSummary') or '')[:1500],
        'web': ap.get('website'), 'staff': ap.get('fullTimeEmployees'), 'city': ap.get('city'), 'at': int(time.time()),
        'ins': pct(raw(mh.get('insidersPercentHeld'))), 'inst': pct(raw(mh.get('institutionsPercentHeld'))),
        'earn': [raw(x) for x in ((ce.get('earnings') or {}).get('earningsDate') or [])][:1] or None,
        'exDiv': raw(ce.get('exDividendDate')), 'divD': raw(ce.get('dividendDate')),
    }
    q = ((r.get('incomeStatementHistoryQuarterly') or {}).get('incomeStatementHistory')) or []
    y = ((r.get('incomeStatementHistory') or {}).get('incomeStatementHistory')) or []
    ser = lambda L, k: [[(x.get('endDate') or {}).get('fmt'), raw(x.get(k))] for x in reversed(L) if raw(x.get(k)) and (x.get('endDate') or {}).get('fmt')][-5:] or None
    f = fin(sym) or {}
    o['fin'] = {'qr': ser(q, 'totalRevenue'), 'qp': ser(q, 'netIncome'), 'yr': f.get('yr') or ser(y, 'totalRevenue'), 'yp': f.get('yp') or ser(y, 'netIncome')}
    if not any(o['fin'].values()):
        o['fin'] = None
    if NEWS_OK.get(sym):
        o['news'] = news(o.get('name') or sym)
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in o.items() if v not in (None, '')}


def fin(sym):
    """Revenue and net profit: last 4 years and last 5 quarters (Yahoo fundamentals timeseries)."""
    now = int(time.time())
    types = 'annualTotalRevenue,annualNetIncome'
    j = getj(f'https://query2.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{urllib.parse.quote(sym)}.NS'
             f'?type={types}&period1={now - 5 * 365 * 86400}&period2={now}')
    out = {}
    for r in ((j or {}).get('timeseries') or {}).get('result') or []:
        t = (r.get('meta') or {}).get('type', [None])[0]
        vals = [v for v in (r.get(t) or []) if v and v.get('reportedValue')]
        if t and vals:
            out[t] = [[v['asOfDate'], v['reportedValue'].get('raw')] for v in vals][-5:]
    if not out:
        return None
    return {'yr': out.get('annualTotalRevenue'), 'yp': out.get('annualNetIncome'), 'qr': out.get('quarterlyTotalRevenue'), 'qp': out.get('quarterlyNetIncome')}


NEWS_OK = {}


def news(name):
    """Company headlines from Google News, last 30 days."""
    import xml.etree.ElementTree as ET, html, email.utils
    q = '"' + re.sub(r'\s+(Limited|Ltd\.?)$', '', name, flags=re.I) + '" when:30d'
    t = get('https://news.google.com/rss/search?' + urllib.parse.urlencode({'q': q, 'hl': 'en-IN', 'gl': 'IN', 'ceid': 'IN:en'}), tries=2, timeout=12)
    if not t:
        return None
    out = []
    try:
        for it in list(ET.fromstring(t).iter('item'))[:8]:
            title, link, src = it.findtext('title') or '', it.findtext('link') or '', it.findtext('source') or ''
            if src and title.endswith(' - ' + src):
                title = title[:-len(' - ' + src)]
            try:
                at = int(email.utils.parsedate_to_datetime(it.findtext('pubDate')).timestamp())
            except Exception:
                at = None
            if title and link:
                out.append({'t': html.unescape(title)[:200], 's': src, 'u': link, 'at': at})
    except Exception:
        return None
    return out or None


def domain(url):
    if not url:
        return None
    h = urllib.parse.urlparse(url if '://' in url else 'https://' + url).hostname or ''
    return h[4:] if h.startswith('www.') else h or None


def info(S, budget=float(os.environ.get('INFO_BUDGET', '2700'))):
    """Refresh the oldest company figures first, within a time budget (seconds)."""
    dom_path = f'{OUT}/dom.json'
    try:
        dom = json.load(open(dom_path))
    except Exception:
        dom = {}
    def age(s):
        try:
            return json.load(open(f'{OUT}/f/{s}.json')).get('at', 0)
        except Exception:
            return 0
    try:
        live = json.load(open('data/live.json'))['stocks']
        for x in sorted(live, key=lambda x: -(x.get('mc') or 0))[:1200]:
            NEWS_OK[x['s']] = 1
    except Exception:
        pass
    order = sorted(S, key=age)
    cr = crumb()
    start, n = time.time(), 0
    for i in range(0, len(order), 8):
        if time.time() - start > budget:
            break
        part = order[i:i + 8]
        with ThreadPoolExecutor(4) as ex:
            got = list(ex.map(lambda s: info_one(s, cr), part))
        for s, o in zip(part, got):
            if o:
                try:  # official NSE results figures win over Yahoo's
                    prev = json.load(open(f'{OUT}/f/{s}.json'))
                    for k in ('fin', 'finSrc', 'finV', 'finAt'):
                        if prev.get('finSrc') == 'nse' and k in prev:
                            o[k] = prev[k]
                except Exception:
                    pass
                save(f'{OUT}/f/{s}.json', o); n += 1
                d = domain(o.get('web'))
                if d:
                    dom[s] = d
    save(dom_path, dict(sorted(dom.items())))
    ind = {}
    for f in os.listdir(f'{OUT}/f'):
        try:
            o = json.load(open(f'{OUT}/f/{f}'))
        except Exception:
            continue
        if o.get('industry'):
            ind.setdefault(o['industry'], []).append([f[:-5], o.get('mcap') or 0, o.get('pe')])
    peers = {}
    for k, v in ind.items():
        v.sort(key=lambda x: -x[1])
        pes = sorted(x[2] for x in v if isinstance(x[2], (int, float)) and 0 < x[2] < 500)
        peers[k] = {'s': [x[0] for x in v[:12]], 'pe': round(pes[len(pes) // 2], 2) if pes else None}
    save(f'{OUT}/ind.json', peers)
    print('info', n, 'refreshed; domains', len(dom))


# ---------------- logos ----------------
AMC = [(r'BEES$|^CPSEETF$|^NAM-INDIA$', 'nipponindiamf.com'), (r'IETF$|^ICICI', 'icicipruamc.com'), (r'^SBI', 'sbimf.com'),
       (r'^HDFC', 'hdfcfund.com'), (r'CASE$', 'zerodhafundhouse.com'), (r'AXIS$|^AXIS', 'axismf.com'), (r'^MO[A-Z0-9]', 'motilaloswalmf.com'),
       (r'^TATA|^TATSILV$', 'tatamutualfund.com'), (r'^GROWW', 'growwmf.in'), (r'^E?BBETF', 'edelweissmf.com'), (r'^[A-Z]+1$|^KOTAK', 'kotakmf.com'),
       (r'^IVZ', 'invescomutualfund.com'), (r'^AONE', 'angelonemf.com'), (r'^MA(FANG|HKTECH|SPTOP|KEINDIA|ESGETF)', 'miraeassetmf.co.in'),
       (r'^UTI', 'utimf.com'), (r'^DSP', 'dspim.com'), (r'^LIC', 'licmf.com'), (r'^(ABSL|BSL)', 'mutualfund.adityabirlacapital.com'),
       (r'^NAVI', 'navimf.com'), (r'^Q(GOLD|NIFTY)', 'quantumamc.com'), (r'^BANDHAN', 'bandhanmutual.com')]


def amc_domain(sym):
    import re
    for pat, d in AMC:
        if re.search(pat, sym):
            return d


def screener_domain(sym):
    import re
    b = get(f'https://www.screener.in/company/{urllib.parse.quote(sym)}/', tries=2)
    if not b:
        return None
    h = b.decode('utf-8', 'replace')
    i = h.find('company-links')
    if i < 0:
        return None
    for u in re.findall(r'href="(https?://[^"]+)"', h[i:i + 3000]):
        d = domain(u)
        if d and not re.search(r'bseindia|nseindia|screener|google|linkedin|twitter|facebook|youtube', d):
            return d


GDEF = None


def img_from(b):
    from PIL import Image
    import io
    try:
        im = Image.open(io.BytesIO(b))
        if getattr(im, 'n_frames', 1) > 1 or im.format == 'ICO':
            try:
                sizes = sorted(im.info.get('sizes') or [im.size])
                im.size = sizes[-1] if im.format == 'ICO' else im.size
            except Exception:
                pass
        im.load()
        return im.convert('RGBA')
    except Exception:
        return None


def icon_candidates(d):
    import re
    yield get(f'https://www.google.com/s2/favicons?domain={d}&sz=256', tries=2)
    for host in (f'www.{d}', d):
        yield get('https://t3.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&size=256&url='
                  + urllib.parse.quote(f'https://{host}', safe=''), tries=1, timeout=10)
    yield get(f'https://www.google.com/s2/favicons?domain=www.{d}&sz=256', tries=1)
    for base in (f'https://www.{d}', f'https://{d}'):
        h = get(base + '/', tries=1, timeout=7)
        if h:
            t = h[:200000].decode('utf-8', 'replace')
            links = re.findall(r'<link[^>]+>', t, re.I)
            for l in links:
                if re.search(r'rel=["\'][^"\']*(apple-touch-icon|icon)[^"\']*["\']', l, re.I):
                    m = re.search(r'href=["\']([^"\']+)["\']', l, re.I)
                    if m and not m.group(1).startswith('data:'):
                        yield get(urllib.parse.urljoin(base + '/', m.group(1)), tries=1, timeout=7)
            yield get(base + '/apple-touch-icon.png', tries=1, timeout=7)
            break
    yield get(f'https://icons.duckduckgo.com/ip3/{d}.ico', tries=1, timeout=7)


def best_icon(d):
    import hashlib
    best = None
    for b in icon_candidates(d):
        if not b or hashlib.md5(b).hexdigest() in (GDEF or ()):
            continue
        im = img_from(b)
        if not im or im.width < 16:
            continue
        bb = im.getbbox()
        if not bb:
            continue
        if not best or im.width > best.width:
            best = im
        if best.width >= 64:
            break
    return best


def logos(S, budget=float(os.environ.get('LOGO_BUDGET', '1500'))):
    """A 96px PNG per company in l/SYM.png, made from the company's own site icon; logos.json lists them."""
    global GDEF
    import hashlib
    from PIL import Image
    start = time.time()
    try:
        dom = json.load(open(f'{OUT}/dom.json'))
    except Exception:
        dom = {}
    try:
        L = json.load(open(f'{OUT}/logos.json'))
    except Exception:
        L = {}
    GDEF = set()
    for u in ('https://www.google.com/s2/favicons?domain=nonexistent-domain-mvp-xyz.invalid&sz=256',
              'https://t3.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&size=256&url=' + urllib.parse.quote('https://nonexistent-domain-mvp-xyz.invalid', safe=''),
              'https://icon.horse/icon/nonexistent-domain-mvp-xyz.invalid', 'https://icons.duckduckgo.com/ip3/nonexistent-domain-mvp-xyz.invalid.ico'):
        g = get(u, tries=1, timeout=10)
        if g:
            GDEF.add(hashlib.md5(g).hexdigest())
    print('default icon hashes', len(GDEF))
    # Brand sites whose icon is easier to get than the listed company's own site
    BRAND = {'NAUKRI': 'naukri.com', 'POLICYBZR': 'policybazaar.com', 'TRENT': 'westside.com', 'NIFTYBEES': 'nipponindiaim.com',
             'GOLDBEES': 'nipponindiaim.com', 'NAM-INDIA': 'nipponindiaim.com', 'BHARTIHEXA': 'airtel.in', 'JSWINFRA': 'jsw.in', 'JSWSTEEL': 'jsw.in'}
    for s in S:
        if s.startswith('ADANI') or s in ('ATGL', 'AMBUJACEM', 'ACC', 'NDTV'):
            BRAND.setdefault(s, 'adani.com')
    for s, d in BRAND.items():
        if s in S and s not in L:
            dom[s] = d
    for s in S:
        if s not in dom:
            d = amc_domain(s)
            if d:
                dom[s] = d
    look = [s for s in S if s not in dom and not amc_domain(s)]
    tried = set(json.load(open(f'{OUT}/nodom.json'))) if os.path.exists(f'{OUT}/nodom.json') else set()
    look = [s for s in look if s not in tried]
    def sc(s):
        time.sleep(0.4)
        return s, screener_domain(s)
    with ThreadPoolExecutor(3) as ex:
        for s, d in ex.map(sc, look[:900]):
            if time.time() - start > budget * 0.4:
                break
            if d:
                dom[s] = d
            else:
                tried.add(s)
    save(f'{OUT}/dom.json', dict(sorted(dom.items())))
    save(f'{OUT}/nodom.json', sorted(tried))
    todo = [s for s in S if s in dom and (s not in L or (L[s] < 64 and time.time() - os.path.getmtime(f'{OUT}/l/{s}.png') > 20 * 86400 if os.path.exists(f'{OUT}/l/{s}.png') else True))]
    os.makedirs(f'{OUT}/l', exist_ok=True)
    cache = {}
    def work(s):
        d = dom[s]
        if d not in cache:
            cache[d] = best_icon(d)
        return s, cache[d]
    n = 0
    for i in range(0, len(todo), 48):
        if time.time() - start > budget:
            break
        with ThreadPoolExecutor(24) as ex:
            for s, im in ex.map(work, todo[i:i + 48]):
                if im is None:
                    continue
                w = im.width
                im = im.crop(im.getbbox())
                side = max(im.size)
                sq = Image.new('RGBA', (side, side), (0, 0, 0, 0))
                sq.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
                sq.resize((96, 96), Image.LANCZOS).save(f'{OUT}/l/{s}.png', optimize=False)
                L[s] = w; n += 1
    # A picture shared by 3+ different websites is a service's stand-in (a letter or globe), not a logo: drop it.
    by = {}
    for s in list(L):
        f = f'{OUT}/l/{s}.png'
        if os.path.exists(f):
            by.setdefault(hashlib.md5(open(f, 'rb').read()).hexdigest(), []).append(s)
        else:
            L.pop(s)
    dropped = 0
    for h, ss in by.items():
        ds = {(dom.get(x) or '').split('.')[0] for x in ss}
        if len(ds) >= 3 and len(os.path.commonprefix(sorted(ds))) < 3:
            for x in ss:
                os.remove(f'{OUT}/l/{x}.png'); L.pop(x, None); dropped += 1
    save(f'{OUT}/logos.json', dict(sorted(L.items())))
    print('dropped stand-in pictures', dropped)
    print('logos', n, 'made;', len(L), 'in all; domains', len(dom), '; took', int(time.time() - start), 's')


if __name__ == '__main__':
    S = syms()
    if 'intra' in MODES:
        intra(S)
    if 'daily' in MODES or not os.path.isdir(f'{OUT}/d'):
        daily(S)
    if 'info' in MODES:
        info(S)
    if MODES & {'info', 'daily', 'nsef'}:
        nse_fund(S)
    if MODES & {'daily', 'ev'}:
        events(S)
    if MODES & {'info', 'fin'}:
        nse_fin(S)
    if 'logos' in MODES:
        logos(S)
