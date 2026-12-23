"""Extra IPO data on top of NSE's official feed.

  gmp_list()      grey-market premium for every live IPO, and the BSE SME issues that NSE does not
                  list, from ipowatch.in's public GMP page
  watch_detail()  one issue's page on ipowatch.in: issue size, fresh issue / OFS, face value,
                  lot, registrar, lead manager, subscription, issue type, allotment/refund/listing dates
  nse_extra()     one NSE issue's official detail: subscription by investor category, face value,
                  lead managers, issue type, prospectus link

GMP is an unofficial grey-market quote; the site labels it so. Nothing here is estimated: a field
the source does not show is left out.
"""
import html, re, datetime as dt

WATCH = 'https://ipowatch.in'
MON = {m: i + 1 for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'])}


def text(h):
    """HTML fragment -> plain text, one space between pieces."""
    h = re.sub(r'(?is)<(script|style)\b.*?</\1>', ' ', h or '')
    h = re.sub(r'(?s)<[^>]+>', ' ', h)
    return re.sub(r'\s+', ' ', html.unescape(h)).strip()


def key(name):
    """Company name -> matching key ('Oravel Stays (Oyo)' and 'Oravel Stays Limited' -> 'oravel stays')."""
    n = re.sub(r'\(.*?\)', ' ', str(name or '').lower())
    n = re.sub(r'\b(limited|ltd|private|pvt|the|india|ipo|co|corp|corporation|company|inc)\b\.?', ' ', n)
    n = re.sub(r'[^a-z0-9 ]', ' ', n)
    return ' '.join(n.split()[:2])


def ddmon(s, today):
    """'17 Dec' or '17 Dec 2026' -> date, picking the year nearest to today when none is given."""
    m = re.match(r'\s*(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?(?:,?\s+(\d{4}))?', s or '')
    if not m or m.group(2).lower() not in MON:
        return None
    d, mo = int(m.group(1)), MON[m.group(2).lower()]
    if m.group(3):
        try:
            return dt.date(int(m.group(3)), mo, d)
        except ValueError:
            return None
    best = None
    for y in (today.year - 1, today.year, today.year + 1):
        try:
            c = dt.date(y, mo, d)
        except ValueError:
            continue
        if best is None or abs((c - today).days) < abs((best - today).days):
            best = c
    return best


def num(s):
    try:
        return float(str(s).replace(',', '').replace('₹', '').strip())
    except Exception:
        return None


CARD = re.compile(
    r'^(?P<n>.+?)\s+(?P<o>\d{1,2} [A-Z][a-z]{2})\s*[-–]\s*(?P<c>\d{1,2} [A-Z][a-z]{2})\s+'
    r'(?P<t>Mainboard|Mainline|NSE Emerge|NSE SME|BSE SME)\s+(?P<s>Open|Closed|Upcoming|Listed|Allotted|Allotment[^G]*?)\s+'
    r'GMP\s+(?P<g>[-+]?₹\s*[-+]?[\d.,]+|₹\s*-|-)\s*[↑↓→]?\s+Price Band\s+₹\s*(?P<p>[\d.,]+)'
    r'(?:.*?Last Updated\s+(?P<u>\d{1,2} [A-Z][a-z]{2} \d{4}))?')


def gmp_list(get, today):
    """[{n, key, slug, open, close, seg, gmp, hi, upd}] from the public GMP page."""
    page = get(WATCH + '/ipo-grey-market-premium-latest-ipo-gmp/', WATCH + '/')
    out, seen = [], set()
    if not page:
        return out, 'no page'
    for m in re.finditer(r'(?is)<a\b[^>]*href="(?:https://ipowatch\.in)?/([a-z0-9-]+)-ipo-details/"[^>]*>(.*?)</a>', page):
        slug, t = m.group(1), text(m.group(2))
        c = CARD.match(t)
        if not c or slug in seen:
            continue
        seen.add(slug)
        g = c.group('g').replace('₹', '').replace(' ', '')
        gmp = num(g) if re.search(r'\d', g) else None
        seg = {'Mainboard': 'MAIN', 'Mainline': 'MAIN', 'NSE Emerge': 'NSE SME', 'NSE SME': 'NSE SME', 'BSE SME': 'BSE SME'}[c.group('t')]
        out.append({'n': c.group('n').strip(), 'key': key(c.group('n')), 'slug': slug, 'seg': seg,
                    'open': ddmon(c.group('o'), today), 'close': ddmon(c.group('c'), today),
                    'gmp': gmp, 'hi': num(c.group('p')) or None, 'upd': c.group('u')})
    listed = {}
    for m in re.finditer(r'(?is)<tr\b[^>]*>(.*?)</tr>', page):
        t = text(m.group(1))
        r = re.match(r'^(.+?)\s+(?:List(?:ing)? Date\s*:?\s+)?(\d{1,2} [A-Z][a-z]{2},? \d{4})\s+(?:Issue Price\s*:?\s+)?₹\s*([\d.,]+)\s+(?:List(?:ing)? Price\s*:?\s+)?₹\s*([\d.,]+)', t)
        if r:
            n = r.group(1).strip()
            h = len(n) // 2
            if len(n) % 2 == 1 and n[:h] == n[h + 1:]:
                n = n[:h]
            listed[key(n)] = {'ld': ddmon(r.group(2).replace(',', ''), today), 'ip': num(r.group(3)), 'lp': num(r.group(4))}
    gmp_list.listed = listed
    return out, ('ok' if out else 'parsed 0 cards; page %d chars' % len(page)) + f'; {len(listed)} listing prices'


def _rows(page):
    """Two-cell table rows and label/value tiles -> {label: value} (first one wins)."""
    kv = {}
    for m in re.finditer(r'(?is)<tr\b[^>]*>\s*<t[dh]\b[^>]*>(.*?)</t[dh]>\s*<t[dh]\b[^>]*>(.*?)</t[dh]>\s*</tr>', page):
        k, v = text(m.group(1)), text(m.group(2))
        if k and v and len(k) < 60:
            kv.setdefault(k.lower(), v)
    return kv


def watch_detail(get, slug, today):
    page = get(f'{WATCH}/{slug}-ipo-details/', WATCH + '/')
    if not page:
        return {}
    kv, full = _rows(page), text(page)
    out = {}

    def cr(v):
        m = re.search(r'([\d.,]+)\s*Cr', v or '')
        return num(m.group(1)) if m else None

    out['size'] = cr(kv.get('total issue size'))
    out['fresh'] = cr(kv.get('fresh issue'))
    out['ofs'] = cr(kv.get('offer for sale'))
    m = re.search(r'([\d,]+)\s*Equity Shares', kv.get('total issue size', ''))
    if m:
        out['shares'] = int(num(m.group(1)))
    m = re.search(r'₹\s*(\d+(?:\.\d+)?)', kv.get('face value', ''))
    if m:
        out['fv'] = num(m.group(1))
    m = re.search(r'([\d,]+)\s*Shares', kv.get('lot size', ''))
    if m:
        out['lot'] = int(num(m.group(1)))
    pb = [num(x) for x in re.findall(r'₹\s*(\d+(?:\.\d+)?)', kv.get('price band', ''))]
    pb = [x for x in pb if x]
    if pb:
        out['pb'] = [min(pb), max(pb)]
    it = kv.get('issue type', '')
    if it:
        out['itype'] = 'Fixed price' if 'fixed' in it.lower() else 'Book building' if 'book' in it.lower() else it
    m = re.search(r'([\d.]+)\s*%', kv.get('retail portion', ''))
    if m:
        out['retail'] = num(m.group(1))
    ex = kv.get('listing at')
    if ex:
        out['ex'] = ex.replace(',', ' &').strip()
    ld = ddmon(kv.get('listing date', ''), today)
    if ld:
        out['list'] = ld
    m = re.search(r'Subscription\s+([\d.]+)\s*x\b', full)
    if m:
        out['sub'] = num(m.group(1))
    m = re.search(r'Registrar\s+(.{3,80}?(?:Limited|Ltd\.?|Private Limited|Pvt\.? Ltd\.?))', full)
    if m:
        out['reg'] = m.group(1).strip()
    m = re.search(r'Lead Managers?\s+(.{3,120}?(?:Limited|Ltd\.?|LLP))', full)
    if m:
        out['lm'] = m.group(1).strip()
    return {k: v for k, v in out.items() if v not in (None, '', 0, 0.0)}


CAT = [('q', r'^Qualified Institutional Buyers'), ('n', r'^Non Institutional Investors$'),
       ('b', r'^Non Institutional Investors\(Bid amount of more than Ten Lakh'),
       ('s', r'^Non Institutional Investors\(Bid amount of more than Two Lakh'),
       ('r', r'^Retail Individual Investors'), ('e', r'^Employees?'), ('t', r'^Total$')]


def nse_extra(j):
    """Fields from NSE's /api/ipo-detail answer."""
    out = {}
    if not isinstance(j, dict):
        return out
    rows = ((j.get('activeCat') or {}).get('dataList') or [])[1:] or [
        {'category': r.get('category'), 'noOfTotalMeant': r.get('noOfTime')} for r in (j.get('bidDetails') or [])]
    cat, cs = {}, {}
    for r in rows:
        c = str(r.get('category') or '').strip()
        for k, pat in CAT:
            if k not in cat and re.search(pat, c, re.I):
                v = num(r.get('noOfTotalMeant'))
                if v is not None:
                    cat[k] = round(v, 2)
                # shares offered and bid, for allotment chances per application
                off = num(r.get('noOfShareOffered') or r.get('noOfSharesOffered'))
                bid = num(r.get('noOfSharesBid') or r.get('noOfsharesBid'))
                if off and bid is not None:
                    cs[k] = [int(off), int(bid)]
    if cs:
        out['cs'] = cs
    if cat:
        out['cat'] = cat
        upd = (j.get('activeCat') or {}).get('updateTime')
        if upd:
            out['catT'] = str(upd).replace('Updated as on ', '')
    for x in ((j.get('issueInfo') or {}).get('dataList') or []):
        t, v = str(x.get('title') or '').strip().lower(), text(str(x.get('value') or '')).strip('"').strip()
        if not v:
            continue
        if t == 'face value':
            m = re.search(r'(\d+(?:\.\d+)?)', v)
            if m:
                out['fv'] = num(m.group(1))
        elif t == 'book running lead managers':
            out['lm'] = v
        elif t == 'issue type':
            out['itype'] = 'Book building' if 'book' in v.lower() else 'Fixed price' if 'fixed' in v.lower() else v
        elif t == 'red herring prospectus' and v.startswith('https://'):
            out['rhp'] = v
        elif t == 'maximum subscription amount for retail investor':
            m = re.search(r'([\d,]+)', v)
            if m:
                out['rmax'] = int(num(m.group(1)))
    return out


IZ = 'https://www.ipowiz.in'


def squash(name):
    """'Eco Fuel Systems (India) Limited' and 'Ecofuel Systems SME' -> 'ecofuelsystems'."""
    n = re.sub(r'\(.*?\)', ' ', str(name or '').lower())
    n = re.sub(r'\b(limited|ltd|private|pvt|the|india|ipo|sme|invit|trust|co|corp|corporation|company|inc)\b\.?', ' ', n)
    return re.sub(r'[^a-z0-9]', '', n)


def gmp_list2(get):
    """Second public GMP page, for issues the first one leaves out. Returns ({squashed name: gmp}, note).
    Reads a table with an IPO column and a GMP column; if there is none, the cards that say 'Grey Market Premium'."""
    out, note = {}, ''
    for path in ('/ipo-grey-market-premium-live-ipo-gmp', '/'):
        page = get(IZ + path, IZ + '/')
        if not page:
            note += f'{path}: no page; '
            continue
        note += f'{path}: {len(page)} chars'
        for tb in re.finditer(r'(?is)<table\b.*?</table>', page):
            t = tb.group(0)
            hdr = [text(h).lower() for h in re.findall(r'(?is)<th\b[^>]*>(.*?)</th>', t)]
            gi = next((n for n, h in enumerate(hdr) if 'gmp' in h and 'est' not in h), None)
            if gi is None:
                continue
            for row in re.finditer(r'(?is)<tr\b[^>]*>(.*?)</tr>', t):
                cells = [text(c) for c in re.findall(r'(?is)<t[dh]\b[^>]*>(.*?)</t[dh]>', row.group(1))]
                if len(cells) <= gi or cells[gi].lower().startswith('gmp'):
                    continue
                m = re.search(r'(-?)\s*₹\s*(-?)\s*([\d,]+(?:\.\d+)?)', cells[gi])
                if not m:
                    continue
                g = num(m.group(3))
                if m.group(1) or m.group(2):
                    g = -g
                name = re.sub(r'\b(Ongoing|Upcoming|Closed|Allotted|Listed|Mainboard|NSE SME|BSE SME|SME)\b', ' ', cells[0])
                k = squash(name)
                if len(k) >= 3 and k not in out:
                    out[k] = g
        if not out:  # cards: "<name> Mainboard Open ... Grey Market Premium ₹0.50"
            flat = text(page)
            for m in re.finditer(r'([A-Z][A-Za-z0-9&.,()\' -]{2,60}?)\s+(?:Mainboard|NSE SME|BSE SME)\s+(?:Open|Closing Today|Upcoming|Closed|Allotted|Listed)\b(?:(?!Grey Market Premium).){0,260}?Grey Market Premium\s*i?\s*(-?)\s*₹\s*(-?)\s*([\d,]+(?:\.\d+)?)', flat):
                g = num(m.group(4))
                if m.group(2) or m.group(3):
                    g = -g
                k = squash(m.group(1))
                if len(k) >= 3 and k not in out:
                    out[k] = g
        note += f' -> {len(out)}; '
        if out:
            break
    return out, note


def find2(g2, name):
    """Match an NSE name to the second page's names (one may have extra words such as 'India' or 'Engineering')."""
    k = squash(name)
    if k in g2:
        return g2[k]
    hit = [v for kk, v in g2.items() if len(kk) >= 6 and len(k) >= 6 and (k.startswith(kk) or kk.startswith(k))]
    return hit[0] if len(hit) == 1 else None
