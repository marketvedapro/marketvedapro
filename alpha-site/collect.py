"""Data for the Alpha-only pages, written to alpha-data/. Runs when the Alpha site is published.
Every step keeps the last saved file if its source does not answer, so a slow source never empties a page.
Sources: AMFI (fund NAVs), NSDL FPI Monitor and SEBI (daily flows), and this app's own saved files (GMP, bullion, company figures).
The monthly world gold/silver series (World Bank and US Federal Reserve, open licences) is refreshed from github.com/datasets."""
import csv, datetime as dt, io, json, os, re, subprocess, sys, tarfile, urllib.request
OUT = 'alpha-data'; os.makedirs(OUT, exist_ok=True)
IST = dt.timezone(dt.timedelta(hours=5, minutes=30)); NOW = dt.datetime.now(IST)
UA = {'User-Agent': 'Mozilla/5.0 (compatible; MarketVedaPro; +https://marketvedapro.com)'}
def get(u, t=90):
    with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=t) as r: return r.read().decode('utf-8', 'replace')
def save(n, o):
    with open(f'{OUT}/{n}.json', 'w', encoding='utf-8') as f: json.dump(o, f, separators=(',', ':'), ensure_ascii=False)
def load(n, d):
    try: return json.load(open(f'{OUT}/{n}.json', encoding='utf-8'))
    except Exception: return d
def git(*a, text=True): return subprocess.run(['git', *a], capture_output=True, text=text, check=True).stdout

# ---------- company figures for the screener, from the app's own hist branch ----------
SEC = {'Banks & finance': 'financial services', 'Industrials': 'industrials|capital goods|construction|services', 'Consumer goods & auto': 'consumer cyclical|consumer durables|textiles|consumer services|automobile and auto components',
       'Metals, chemicals & materials': 'basic materials|chemicals|metals & mining|forest materials|construction materials', 'Healthcare & pharma': 'healthcare', 'IT & technology': 'technology|information technology',
       'FMCG & staples': 'consumer defensive|fast moving consumer goods', 'Real estate': 'real estate|realty', 'Media & telecom': 'communication services|media entertainment & publication|telecommunication', 'Utilities & power': 'utilities|power', 'Oil, gas & energy': 'energy|oil gas & consumable fuels'}
SEC = {x: k for k, v in SEC.items() for x in v.split('|')}
def screener():
    ref = 'FETCH_HEAD'; git('fetch', '-q', '--depth', '1', 'origin', 'hist')
    tf = tarfile.open(fileobj=io.BytesIO(git('archive', ref, 'f', text=False))); S = {}
    r = lambda v, n=1: round(v, n) if isinstance(v, (int, float)) else None
    for m in tf.getmembers():
        if not m.isfile(): continue
        j = json.loads(tf.extractfile(m).read()); de = r(j.get('de'), 4)
        row = [SEC.get((j.get('sector') or '').lower(), ''), r(de / 100, 2) if de is not None else None, r(j.get('dy'), 2), r(j.get('revG')), r(j.get('profitM'))]
        if any(x not in ('', None) for x in row): S[m.name[2:-5]] = row
    if len(S) > 1000: save('scr', {'t': NOW.isoformat(), 'cols': ['sector', 'de', 'dy', 'revG', 'npm'], 's': S})
    return len(S)

# ---------- GMP and bullion rate by day: the last saved copy of each day on main ----------
def daily():
    git('fetch', '-q', '--filter=blob:none', '--shallow-since=' + (NOW - dt.timedelta(days=60)).strftime('%Y-%m-%d'), 'origin', 'main')
    last = {}
    for l in git('log', '--reverse', '--format=%H %cI', 'FETCH_HEAD', '--', 'data/live.json').splitlines():
        h, t = l.split(); last[dt.datetime.fromisoformat(t).astimezone(IST).strftime('%Y-%m-%d')] = h
    G, Au = load('gmp', {}), load('gold', {}); D = {r[0]: r for r in Au.get('d', [])}; today = max(last)
    have = {d for v in G.values() for d, _ in v}
    for d, h in last.items():
        if d in have and d != today: continue
        try: j = json.loads(git('show', h + ':data/live.json'))
        except Exception: continue
        for i in j.get('ipos', []):
            if i.get('gmp') is None or i.get('st') == 'listed': continue
            s = {a: b for a, b in G.get(i['id'], [])}; s[d] = i['gmp']; G[i['id']] = sorted([a, b] for a, b in s.items())
        g = j.get('gold') or {}
        if g.get('g24') and g.get('s'): D[d] = [d, round(g['g24'] / 1.03), round(g['s'] / 1.03)]
    old = (NOW - dt.timedelta(days=60)).strftime('%Y-%m-%d'); G = {k: v for k, v in G.items() if v[-1][0] >= old}
    save('gmp', G); Au['d'] = [D[k] for k in sorted(D)][-400:]; save('gold', Au)
    return f'{len(G)} IPOs, {len(Au["d"])} days of gold'

# ---------- world gold and silver in rupees, monthly ----------
def world():
    raw = 'https://raw.githubusercontent.com/datasets/'
    def ser(u):
        R = list(csv.reader(io.StringIO(get(u)))); return {r[0][:7]: float(r[1]) for r in R[1:] if len(r) > 1 and r[1]}
    au, ag = ser(raw + 'gold-prices/main/data/monthly.csv'), ser(raw + 'silver-prices/main/data/monthly.csv')
    fx = {r[0][:7]: float(r[2]) for r in csv.reader(io.StringIO(get(raw + 'exchange-rates/main/data/monthly.csv'))) if len(r) > 2 and r[1] == 'India' and r[2]}
    oz = 31.1034768; M = [[k, round(au[k] / oz * 10 * fx[k]), round(ag[k] / oz * 1000 * fx[k])] for k in sorted(au) if k >= '2000' and k in fx and k in ag]
    assert len(M) > 300; Au = load('gold', {}); Au['m'] = M; save('gold', Au); return f'{len(M)} months to {M[-1][0]}'

# ---------- mutual funds by category (Direct plan, Growth option) ----------
def navrows(txt):
    cat, hd = '', None
    for l in txt.splitlines():
        l = l.strip()
        if not l: continue
        p = [x.strip() for x in l.split(';')]
        if len(p) < 4:
            m = re.search(r'\(\s*(.+?)\s*\)\s*$', l)
            if m and re.search(r'schemes?\s*\(', l, re.I): cat = m.group(1) if re.match(r'open', l, re.I) else ''
            continue
        if not p[0].isdigit(): hd = [x.lower() for x in p]; continue
        if not hd or len(p) < len(hd): continue
        r = dict(zip(hd, p)); nm = r.get('scheme name', ''); nav = r.get('net asset value', '')
        try: nav = float(nav.replace(',', ''))
        except ValueError: continue
        try: d = dt.datetime.strptime(r.get('date', ''), '%d-%b-%Y').date()
        except ValueError: continue
        if nav > 0: yield p[0], nm, (r.get('plan', '') + ' ' + r.get('option', '')), nav, d, cat
# AMFI lists some funds under SEBI's older category names and some under the newer ones. Both go into one list here.
ALIAS = [(r'elss', 'ELSS (tax saving)'), (r'sectoral|thematic', 'Sectoral and thematic'), (r'balanced advantage|dynamic asset', 'Balanced Advantage'), (r'equity savings', 'Equity Savings'), (r'multi asset', 'Multi Asset Allocation'),
         (r'banking and psu', 'Banking and PSU'), (r'ultra short (duration|term)', 'Ultra Short Term'), (r'^short (duration|term)', 'Short Term'), (r'^medium (duration|term)', 'Medium Term'), (r'^long (duration|term)', 'Long Term'), (r'dynamic (bond|term)', 'Dynamic Term'), (r'float', 'Floating Rate')]
def catname(c):
    c = c.replace('\u2019', "'"); g, _, n = c.partition(' - '); n = (n or g).strip(); a = (g + ' ' + n).lower()
    if re.search(r'fof|fund of funds', a): return 'Other|Fund of funds, ' + ('overseas' if 'overseas' in a else 'India')
    if 'index fund' in a: return 'Other|Index funds'
    if 'etf' in a: return 'Other|ETFs'
    if 'life cycle' in a: return 'Other|Life cycle funds'
    if 'child' in a: return "Other|Children's funds"
    if 'retirement' in a: return 'Other|Retirement funds'
    top = 'Equity' if g.lower().startswith('equity') else 'Hybrid' if g.lower().startswith('hybrid') else 'Debt' if re.match(r'debt|income', g, re.I) else 'Other'
    for r, t in ALIAS:
        if re.search(r, n, re.I): return top + '|' + t
    return top + '|' + re.sub(r'\s+Fund$', '', n)
def funds():
    txt = get('https://portal.amfiindia.com/spages/NAVAll.txt'); print('  AMFI header:', txt.splitlines()[0][:200])
    today = NOW.date(); F = {}
    for c, nm, po, nav, d, cat in navrows(txt):
        s = nm + ' ' + po
        if cat and re.search(r'direct', s, re.I) and re.search(r'growth', s, re.I) and not re.search(r'idcw|dividend|bonus|payout|segregated|unclaimed', s, re.I) and (today - d).days <= 10:
            F[c] = {'n': nm, 'nav': nav, 'd': d, 'cat': cat, 'r': {}}
    print('  funds:', len(F), 'categories:', len({f['cat'] for f in F.values()})); assert len(F) > 300
    ds = [f['d'] for f in F.values() if f['d'] <= today]; asof = max(set(ds), key=ds.count)  # liquid funds carry the next holiday's date
    for y in (1, 3, 5):
        try: to = asof.replace(year=asof.year - y)
        except ValueError: to = asof - dt.timedelta(days=365 * y + 1)
        a, b = (to - dt.timedelta(days=5)).strftime('%d-%b-%Y'), to.strftime('%d-%b-%Y'); best = {}
        try: old = get(f'https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx?frmdt={a}&todt={b}', 180)
        except Exception as e: print('  history', y, 'failed:', e); continue
        for c, _, _, nav, d, _ in navrows(old):
            if c in F and d <= to and (c not in best or d > best[c][1]): best[c] = (nav, d)
        for c, (nav, d) in best.items():
            g = F[c]['nav'] / nav; yrs = (F[c]['d'] - d).days / 365.25
            if .02 < g < 60: F[c]['r'][y] = round((g ** (1 / yrs) - 1) * 100, 2)
        print('  history', y, 'y:', len(best), 'funds')
    C = {}
    for c, f in F.items(): C.setdefault(catname(f['cat']), []).append([int(c), f['n'], f['nav'], f['r'].get(1), f['r'].get(3), f['r'].get(5)])
    assert sum(1 for f in F.values() if 1 in f['r']) > 200, 'no past NAVs'
    save('funds', {'t': NOW.isoformat(), 'd': asof.isoformat(), 'c': {k: sorted(v, key=lambda r: r[1]) for k, v in sorted(C.items(), key=lambda x: (['Equity', 'Hybrid', 'Debt', 'Other'].index(x[0].split('|')[0]), x[0]))}}); print('  categories:', ', '.join(f'{k} {len(v)}' for k, v in C.items())); return f'{len(F)} funds'

ok = 0
for f in (screener, daily, world, funds):
    try: print(f.__name__, '->', f()); ok += 1
    except Exception as e: print(f'::warning::{f.__name__} kept the last saved data: {type(e).__name__} {str(e)[:200]}')
print(ok, 'of 4 refreshed')
