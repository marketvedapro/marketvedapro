"""Company details for each IPO, read once from its Red Herring Prospectus (RHP) that NSE publishes.

Writes data/ipo_info.json: {ipo id: {web, about, prom, obj: [[text, ₹ crore]], fin: {cols, unit, rev, pat, nw, tot}}}.
Only the RHP's own words and numbers are used; anything not found is left out.
"""
import io, json, os, re, sys, time, urllib.request, zipfile

OUT = 'data/ipo_info.json'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
BUDGET = float(os.environ.get('RHP_BUDGET', '240'))
VER = 2


def fetch(url):
    for t in range(2):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': 'https://www.nseindia.com/'}), timeout=90)
            return r.read()
        except Exception as e:
            print('fetch', url, e)
            time.sleep(2)
    return None


def pdf_text(raw, pages=110):
    from pypdf import PdfReader
    rd = PdfReader(io.BytesIO(raw))
    out = []
    for i, p in enumerate(rd.pages[:pages]):
        try:
            out.append(p.extract_text() or '')
        except Exception:
            out.append('')
    return out


def clean(s):
    return re.sub(r'\s+', ' ', s or '').strip()


def num(s):
    s = s.replace(',', '').strip()
    neg = s.startswith('(') and s.endswith(')')
    s = s.strip('()')
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


SKIP_DOMAINS = re.compile(r'sebi|nseindia|bseindia|registrar|kfin|linkintime|mufg|bigshare|skyline|purva|maashitla|cameo|capital|securities|advisors|advisor|financial|markets|ventures|cdsl|nsdl|rbi\.org', re.I)


def website(cover):
    for m in re.finditer(r'(?:Website|Web\s*site)\s*[:\-]?\s*((?:https?://)?(?:www\.)?[a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)+)', cover, re.I):
        d = re.sub(r'^https?://', '', m.group(1).lower()).rstrip('.;,')
        d = re.sub(r'^www\.', '', d)
        if not SKIP_DOMAINS.search(d):
            return d
    return None


def promoters(cover):
    m = re.search(r'(?:OUR\s+)?(?:INDIVIDUAL\s+)?PROMOTERS?(?:\s+OF\s+OUR\s+COMPANY)?\s*:\s*(.{5,400}?)(?:\s{2,}|DETAILS OF|INITIAL PUBLIC|PUBLIC OFFER|$)', cover, re.S)
    if not m:
        return None
    t = clean(m.group(1))
    t = re.split(r'\b(?:DETAILS|INITIAL|THE OFFER|For further)', t)[0].strip(' ,.;')
    return t[:300] if 5 < len(t) else None


def about(text):
    for pat in (r'Summary of (?:the )?primary business[^\n]*?\n?(.{200,1600})', r'(?:Our Company|We) (?:is|are) (?:an?|one of)[^\n].{150,1400}'):
        m = re.search(pat, text, re.I | re.S)
        if m:
            t = clean(m.group(1) if m.groups() else m.group(0))
            t = re.split(r'(?:Summary of (?:the )?(?:Industry|Objects|Offer)|For further details|Name of the Promoters)', t, flags=re.I)[0]
            sents = re.split(r'(?<=[.!])\s+', t)
            outp = ''
            for s_ in sents:
                if len(outp) + len(s_) > 700:
                    break
                outp += s_ + ' '
            outp = outp.strip()
            if len(outp) > 80:
                return outp
    return None


def unit_of(win):
    m = re.search(r'(?:₹|Rs\.?|INR)\s*in\s*(million|lakhs?|lacs?|crores?)', win, re.I) or re.search(r'in\s+(million|lakhs?|lacs?|crores?)', win, re.I)
    u = (m.group(1).lower() if m else '')
    return 'mn' if u.startswith('mill') else 'lakh' if u.startswith(('lakh', 'lac')) else 'cr' if u.startswith('crore') else None


NUM = r'\(?-?[\d,]+\.?\d*\)?'


def row(win, label):
    m = re.search(label + r'[^\n\d(]{0,90}?\s(' + NUM + r')\s+(' + NUM + r')(?:\s+(' + NUM + r'))?(?:\s+(' + NUM + r'))?', win, re.I)
    if not m:
        return None
    vals = [num(x) for x in m.groups() if x]
    return vals if len(vals) >= 2 and all(v is not None for v in vals) else None


def fin_summary(text):
    m = re.search(r'Summary of (?:the )?(?:selected )?(?:restated )?(?:consolidated |standalone )?financial (?:information|statements)', text, re.I)
    if not m:
        return None
    win = text[m.start():m.start() + 6000]
    f = {'unit': unit_of(win)}
    f['rev'] = row(win, r'Revenue from operations')
    f['tot'] = row(win, r'Total income')
    f['pat'] = row(win, r'(?:Restated )?(?:net )?(?:profit|loss|profit\s*/\s*\(loss\)|profit\s*\(loss\))\s*(?:after tax|for the (?:year|period))')
    f['nw'] = row(win, r'Net\s*worth')
    cols = re.findall(r'(?:(?:three|six|nine)\s+months?\s+(?:period\s+)?ended\s+)?((?:March|June|September|December)\s+\d{1,2},\s+\d{4})|(?:Fiscal|FY|Financial Year)\s*(\d{4})', win[:3000])
    labs = []
    for a, b in cols:
        l = ('FY' + b[2:]) if b else a
        if l not in labs:
            labs.append(l)
    f['cols'] = labs[:4]
    if not (f['rev'] or f['pat']):
        return None
    return {k: v for k, v in f.items() if v}


def objects(text):
    m = re.search(r'(?:Summary of )?Objects of the (?:Offer|Issue)', text, re.I)
    if not m:
        return None
    win = text[m.start():m.start() + 3500]
    out = []
    for mm in re.finditer(r'\n\s*(?:\d+\.\s*)?([A-Z][A-Za-z][^\n]{8,140}?)\s+([\d,]+\.\d{1,2})\s*(?=\n)', win):
        t = clean(mm.group(1))
        if re.search(r'total|net proceeds|gross proceeds|particulars|s\. ?no|amount', t, re.I):
            continue
        out.append([t[:120], num(mm.group(2))])
        if len(out) >= 6:
            break
    return out or None


def one(i):
    raw = fetch(i['rhp'])
    if not raw:
        return None
    if raw[:2] == b'PK':
        z = zipfile.ZipFile(io.BytesIO(raw))
        pdfs = sorted([n for n in z.namelist() if n.lower().endswith('.pdf')], key=lambda n: -z.getinfo(n).file_size)
        if not pdfs:
            return None
        raw = z.read(pdfs[0])
    pages = pdf_text(raw)
    cover = '\n'.join(pages[:2])
    text = '\n'.join(pages)
    d = {'v': VER, 'at': int(time.time())}
    for k, fn, src in (('web', website, cover), ('prom', promoters, cover), ('about', about, text), ('fin', fin_summary, text), ('obj', objects, text)):
        try:
            v = fn(src)
        except Exception as e:
            print('rhp', i['id'], k, e)
            v = None
        if v:
            d[k] = v
    return d


def main():
    try:
        ipos = json.load(open('data/live.json'))['ipos']
    except Exception as e:
        print('no ipos', e)
        return
    try:
        info = json.load(open(OUT))
    except Exception:
        info = {}
    start = time.time()
    todo = [i for i in ipos if i.get('rhp') and str(i['rhp']).startswith('http') and (info.get(i['id']) or {}).get('v') != VER]
    order = {'open': 0, 'soon': 1, 'upcoming': 1, 'allot': 2}
    todo.sort(key=lambda i: order.get(i.get('st'), 3))
    for i in todo:
        if time.time() - start > BUDGET:
            break
        d = one(i)
        if d:
            info[i['id']] = d
            print('rhp', i['id'], {k: (v if k != 'about' else v[:80]) for k, v in d.items() if k not in ('v', 'at')})
    live_ids = {i['id'] for i in ipos}
    info = {k: v for k, v in info.items() if k in live_ids}
    with open(OUT, 'w') as f:
        json.dump(info, f, separators=(',', ':'), ensure_ascii=False)
    print('ipo info', len(info), 'of', len(ipos))


if __name__ == '__main__':
    main()
