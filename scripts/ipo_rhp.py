"""Company details for each IPO, read once from its Red Herring Prospectus (RHP) that NSE publishes.

Writes data/ipo_info.json: {ipo id: {web, about, prom, obj: [[text, ₹ crore]], fin: {cols, unit, rev, pat, nw, tot}}}.
Only the RHP's own words and numbers are used; anything not found is left out.
"""
import io, json, os, re, sys, time, urllib.request, zipfile

OUT = 'data/ipo_info.json'
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36'
BUDGET = float(os.environ.get('RHP_BUDGET', '270'))
VER = 4


def fetch(url):
    for t in range(2):
        try:
            r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA, 'Referer': 'https://www.nseindia.com/'}), timeout=90)
            return r.read()
        except Exception as e:
            print('fetch', url, e)
            time.sleep(2)
    return None


def pdf_text(raw, pages=150):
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
    w = _website(cover)
    if w:
        return w
    for m in re.finditer(r'[A-Za-z0-9._%+-]+@([a-z0-9][a-z0-9\-]*(?:\.[a-z0-9\-]+)+)', cover, re.I):
        d = m.group(1).lower()
        if not SKIP_DOMAINS.search(d) and not re.search(r'gmail|yahoo|hotmail|outlook|rediff', d):
            return d
    return None


def _website(cover):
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
    pat = r'(?:Summary of (?:the )?(?:our )?(?:primary )?business(?: of our Company)?|Primary business of (?:our|the) Company|Overview of (?:our )?business|Business overview|Brief (?:summary|overview) of (?:our )?business)\s*[:.]?\s*(.{200,2000})'
    for m in re.finditer(pat, text, re.I | re.S):
        t = clean(m.group(1))
        if re.match(r'^[\d .]{0,8}(?:SUMMARY|Summary of|\.{3,})', t) or '....' in t[:120]:
            continue  # table of contents
        if not re.search(r'\b(?:We|Our Company|The Company|is engaged|are engaged|is a|are a|is one|are one)\b', t[:260]):
            continue
        t = re.split(r'(?:Summary of (?:the )?(?:Industry|Objects|Offer|outstanding)|For further details|Name of the Promoters?|Our Promoters? (?:are|is))', t, flags=re.I)[0]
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


NUM = r'\(?-?\d[\d,]*\.\d+\)?|\(?-?\d{1,3}(?:,\d{2,3})+\)?'


def row(win, label):
    m = re.search(label + r'[^\n\d(]{0,90}?\s(' + NUM + r')\s+(' + NUM + r')(?:\s+(' + NUM + r'))?(?:\s+(' + NUM + r'))?', win, re.I)
    if not m:
        return None, None
    vals = [num(x) for x in m.groups() if x]
    return (vals, m.start()) if len(vals) >= 2 and all(v is not None for v in vals) else (None, None)


def col_labels(head):
    labs = []
    for mm in re.finditer(r'((?:three|six|nine)\s+months?\s+(?:period\s+)?ended\s+)?((?:March|June|September|December)\s+\d{1,2},\s*\d{4})|(?:Fiscal|FY|Financial Year)\s*(\d{4})', head, re.I):
        part, dte, fy = mm.groups()
        if fy:
            l = 'FY' + fy[2:]
        else:
            mo, yr = re.match(r'(\w+)\s+\d{1,2},\s*(\d{4})', dte).groups()
            l = ('FY' + yr[2:]) if mo == 'March' and not part else mo[:3] + ' ' + yr
        labs.append(l)
    return labs


def _key(l):
    MO = {'Mar': 3, 'Jun': 6, 'Sep': 9, 'Dec': 12}
    if l.startswith('FY'):
        return (2000 + int(l[2:]), 3)
    mo, yr = l.split()
    return (int(yr), MO.get(mo, 0))


def _desc(labs):
    try:
        k = [_key(l) for l in labs]
    except Exception:
        return False
    return len(set(k)) == len(k) and all(a > b for a, b in zip(k, k[1:]))


def fin_summary(text):
    for m in re.finditer(r'Summary of (?:the )?(?:selected )?(?:restated )?(?:consolidated |standalone )?financial (?:information|statements|data)', text, re.I):
        win = text[m.start():m.start() + 7000]
        rev, rp = row(win, r'Revenue from operations')
        if not rev:
            rev, rp = row(win, r'Total (?:revenue|income)')
        if not rev:
            continue
        pat, _ = row(win, r'(?:Restated\s+)?(?:Net\s+)?Profit[^\n\d]{0,45}?(?:after tax|for the (?:period|year))')
        nw, _ = row(win, r'Net\s*worth')
        labs = col_labels(win[max(0, rp - 1500):rp])
        n = len(rev)
        if len(labs) < n:
            continue  # cannot tell which year each number is: leave it out
        labs = labs[-n:] if len(labs) > n else labs
        if not _desc(labs):
            continue  # the year labels do not line up with the numbers: never show unsure figures
        f = {'unit': unit_of(win), 'cols': labs, 'rev': rev}
        if pat and len(pat) == n:
            f['pat'] = pat
        if nw and len(nw) == n:
            f['nw'] = nw
        if f['unit']:
            return f
    return None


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


def rhp_pdf(url):
    raw = fetch(url)
    if raw and raw[:2] == b'PK':
        z = zipfile.ZipFile(io.BytesIO(raw))
        pdfs = sorted([n for n in z.namelist() if n.lower().endswith('.pdf')], key=lambda n: -z.getinfo(n).file_size)
        raw = z.read(pdfs[0]) if pdfs else None
    return raw


def _placed(pg):
    """Image XObject names drawn on a page, with the top edge of each (0 = page bottom, 1 = page top)."""
    from pypdf.generic import ContentStream
    H = float(pg.mediabox.height) or 1
    xo = (pg.get('/Resources') or {}).get('/XObject') or {}
    xo = xo.get_object() if hasattr(xo, 'get_object') else xo
    out, st, m = [], [], [1, 0, 0, 1, 0, 0]
    try:
        ops = ContentStream(pg.get_contents(), pg.pdf).operations
    except Exception:
        return out
    for args, op in ops:
        if op == b'q':
            st.append(m[:])
        elif op == b'Q' and st:
            m = st.pop()
        elif op == b'cm' and len(args) == 6:
            a, b, c, d, e, f = [float(x) for x in args]
            m = [a * m[0] + b * m[2], a * m[1] + b * m[3], c * m[0] + d * m[2], c * m[1] + d * m[3], e * m[0] + f * m[2] + m[4], e * m[1] + f * m[3] + m[5]]
        elif op == b'Do' and args:
            o = xo.get(args[0])
            o = o.get_object() if o is not None else None
            if o is not None and o.get('/Subtype') == '/Image':
                top = (m[5] + max(m[3], 0)) / H
                out.append((str(args[0]).lstrip('/'), top))
    return out


def rhp_logo(raw):
    """The company logo on the RHP cover: the highest picture on page 1 that is logo-sized, not blank, not the QR code.
    Lead managers' logos sit lower on the cover, so only the top part of the page is used."""
    from pypdf import PdfReader
    from PIL import ImageStat, ImageChops, Image
    rd = PdfReader(io.BytesIO(raw))
    for pg in rd.pages[:2]:
        try:
            imgs = {f.name.rsplit('.', 1)[0]: f for f in pg.images}
        except Exception:
            continue
        placed = sorted(_placed(pg), key=lambda t: -t[1])
        print('rhp cover', [(n, round(t, 2), getattr(imgs.get(n), 'image', None) and imgs[n].image.size) for n, t in placed][:8], 'images', len(imgs))
        for name, top in placed:
            if top < 0.6:
                break
            f = imgs.get(name)
            if f is None:
                continue
            try:
                im = f.image.convert('RGBA')
            except Exception:
                continue
            w, h = im.size
            if w < 40 or h < 24 or w > 3000 or h > 3000 or max(w / h, h / w) > 5:
                continue
            bb = im.getchannel('A').getbbox()
            if bb and bb != (0, 0) + im.size:
                im = im.crop(bb)
            rgb = im.convert('RGB')
            diff = ImageChops.difference(rgb, Image.new('RGB', rgb.size, (255, 255, 255))).convert('L').point(lambda v: 255 if v > 18 else 0)
            bb = diff.getbbox()
            if not bb:
                continue
            im = im.crop(bb)
            st = ImageStat.Stat(im.convert('L'), mask=im.getchannel('A'))
            w, h = im.size
            print('rhp cand', name, im.size, round(st.mean[0]), round(st.stddev[0]), is_qr(im), f.image.mode)
            if st.mean[0] > 232 or st.stddev[0] < 12:
                continue
            if w < 32 or h < 20 or is_qr(im):
                continue
            return im
    return None


def is_qr(im):
    """RHP covers carry a SEBI QR code: square, half black, many black/white flips on every row."""
    w, h = im.size
    if not 0.8 < w / h < 1.25:
        return False
    g = im.convert('L').resize((96, 96))
    px = g.load()
    dark = sum(1 for y in range(96) for x in range(96) if px[x, y] < 100) / 9216
    flips = sum(1 for y in range(0, 96, 4) for x in range(1, 96) if (px[x, y] < 128) != (px[x - 1, y] < 128)) / 24
    return 0.3 < dark < 0.7 and flips > 9


def rhp_logos(ipos, info, budget):
    """Cover logo from the RHP for IPOs whose website gave no clear logo (like the listing sites show)."""
    start = time.time()
    for i in ipos:
        if time.time() - start > budget:
            break
        d = info.get(i['id'])
        if d and d.get('rlv') != 5:
            d.pop('rlt', None)
            if d.get('lgs') == 'rhp':
                for x in ('lg', 'lgq', 'lgs', 'lgt'):
                    d.pop(x, None)
        if not d or not str(i.get('rhp', '')).startswith('http') or d.get('rlt') or d.get('lgs') == 'rhp':
            continue
        if d.get('lg') and d.get('lgq', 0) >= 64:
            continue
        d['rlt'], d['rlv'] = int(time.time()), 5
        try:
            raw = rhp_pdf(i['rhp'])
            im = rhp_logo(raw) if raw else None
        except Exception as e:
            print('rhp logo', i['id'], e)
            im = None
        if im is None:
            print('rhp logo', i['id'], 'none')
            continue
        os.makedirs(LOGO_DIR, exist_ok=True)
        for e in ('png', 'svg'):
            try:
                os.remove(f'{LOGO_DIR}/{i["id"]}.{e}')
            except OSError:
                pass
        q = min(im.size)
        im.thumbnail((160, 160))
        im.save(f'{LOGO_DIR}/{i["id"]}.png')
        d.update({'lg': f'{i["id"]}.png?{int(time.time())}', 'lgq': q, 'lgs': 'rhp', 'lgw': d.get('web'), 'lgv': 3, 'lgt': int(time.time())})
        print('rhp logo', i['id'], im.size)


def one(i):
    raw = rhp_pdf(i['rhp'])
    if not raw:
        return None
    pages = pdf_text(raw)
    cover = '\n'.join(pages[:4])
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


LOGO_DIR = 'data/ipo_logo'


def get(url, timeout=15):
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'}), timeout=timeout)
        return r.read(3_000_000), r.geturl(), r.headers.get('Content-Type', '')
    except Exception as e:
        print('logo get', url, str(e)[:80])
        return None, url, ''


def _img(raw):
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(raw))
        if getattr(im, 'n_frames', 1) > 1 and im.format == 'ICO':
            im = max((im.ico.getimage(s) for s in im.ico.sizes()), key=lambda x: x.size[0])
        im.load()
        return im.convert('RGBA')
    except Exception:
        return None


def company_logo(web):
    """Best square-ish logo for a company website: big site icons first, then the header logo."""
    from urllib.parse import urljoin
    cands = []  # (score, kind, url)
    inline_svg = []
    html, base, _ = get('https://' + web)
    if html is None:
        html, base, _ = get('https://www.' + web)
    if html:
        h = html.decode('utf-8', 'ignore')[:400000]
        for tag in re.findall(r'<link\b[^>]*>', h, re.I):
            rel = (re.search(r'rel=["\']([^"\']+)', tag, re.I) or [None, ''])[1].lower()
            href = (re.search(r'href=["\']([^"\']+)', tag, re.I) or [None, ''])[1]
            if href and 'icon' in rel:
                sz = re.search(r'sizes=["\'](\d+)', tag, re.I)
                cands.append((int(sz.group(1)) if sz else (180 if 'apple' in rel else 32), 'icon', urljoin(base, href)))
        for tag in re.findall(r'<img\b[^>]*>', h, re.I)[:80]:
            if re.search(r'logo', tag, re.I):
                src = (re.search(r'\b(?:data-src|src)=["\']([^"\']+)', tag, re.I) or [None, ''])[1]
                if src and not src.startswith('data:'):
                    cands.append((60, 'img', urljoin(base, src)))
                    break
        # share image, when it is clearly the logo (file named after the company or "logo")
        stem = re.sub(r'[^a-z]', '', web.split('.')[0].lower())[:6]
        for m in re.finditer(r'<meta\b[^>]*(?:og:image|twitter:image)[^>]*>', h, re.I):
            u = (re.search(r'content=["\']([^"\']+)', m.group(0), re.I) or [None, ''])[1]
            fn = re.sub(r'[^a-z]', '', u.lower().rsplit('/', 1)[-1])
            if u and ('logo' in fn or (len(stem) >= 4 and stem in fn)):
                cands.append((57, 'img', urljoin(base, u)))
                break
        # header logo drawn as inline SVG
        for m in re.finditer(r'<(?:a|div|span|header)\b[^>]*(?:logo|brand|href=["\']/["\'])[^>]*>\s*(?:<[^>]+>\s*){0,3}?(<svg\b.*?</svg>)', h[:200000], re.I | re.S):
            svg = m.group(1)
            if 400 < len(svg) < 200000 and '<use' not in svg[:2000]:
                if 'xmlns=' not in svg[:300]:
                    svg = svg.replace('<svg', '<svg xmlns="http://www.w3.org/2000/svg"', 1)
                inline_svg.append(svg)
                break
        # logo as a CSS background (in the page or its first stylesheets)
        css = h
        for href in re.findall(r'<link\b[^>]*rel=["\']stylesheet["\'][^>]*href=["\']([^"\']+)', h, re.I)[:4]:
            raw, _, _ = get(urljoin(base, href), 10)
            if raw:
                css += raw.decode('utf-8', 'ignore')[:600000]
                base_css = urljoin(base, href)
                for u in re.findall(r'url\(["\']?([^)"\']*logo[^)"\']*)', raw.decode('utf-8', 'ignore'), re.I)[:2]:
                    cands.append((58, 'img', urljoin(base_css, u)))
        for u in re.findall(r'url\(["\']?([^)"\']*logo[^)"\']*)', h, re.I)[:2]:
            cands.append((58, 'img', urljoin(base, u)))
    cands.append((40, 'g', f'https://t1.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=https://{web}&size=128'))
    cands.append((16, 'ico', f'https://{web}/favicon.ico'))
    best = None
    for score, kind, url in sorted(cands, key=lambda c: -c[0])[:8]:
        raw, _, ct = get(url)
        if not raw:
            continue
        if url.lower().split('?')[0].endswith('.svg') or 'svg' in ct:
            if best is None or best[0] < 64:
                best = (64, 'svg', raw)
            continue
        im = _img(raw)
        if im is None:
            continue
        bb = im.getchannel('A').getbbox()
        if bb and bb != (0, 0) + im.size:
            im = im.crop(bb)
        w, hgt = im.size
        if w < 16 or (kind == 'icon' and w / max(hgt, 1) > 1.6):
            continue
        q = min(w, hgt) if w / max(hgt, 1) <= 1.6 else min(w, hgt) // 4
        if best is None or q > best[0]:
            best = (q, 'png', im)
        if q >= 96:
            break
    if inline_svg and (best is None or best[0] < 48):
        best = (64, 'svg', inline_svg[0].encode())
    if not best:
        return None
    os.makedirs(LOGO_DIR, exist_ok=True)
    return best


def logos(info, budget=60):
    start = time.time()
    for k, d in info.items():
        if time.time() - start > budget:
            break
        if d.get('lgs') == 'rhp' or not d.get('web') or (d.get('lg') and d.get('lgw') == d['web'] and d.get('lgq', 0) >= 48 and d.get('lgv') == 3):
            continue
        if d.get('lgt') and time.time() - d['lgt'] < 86400 * 3 and d.get('lgw') == d['web'] and d.get('lgv') == 3:
            continue
        d['lgt'], d['lgw'], d['lgv'] = int(time.time()), d['web'], 3
        try:
            b = company_logo(d['web'])
        except Exception as e:
            print('logo', k, e)
            b = None
        if not b:
            print('logo', k, 'none')
            continue
        q, ext, v = b
        for e in ('png', 'svg'):
            try:
                os.remove(f'{LOGO_DIR}/{k}.{e}')
            except OSError:
                pass
        if ext == 'svg':
            open(f'{LOGO_DIR}/{k}.svg', 'wb').write(v)
        else:
            v.thumbnail((128, 128))
            v.save(f'{LOGO_DIR}/{k}.png')
        d['lg'], d['lgq'] = f'{k}.{ext}?{int(time.time())}', q
        print('logo', k, ext, q)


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
    try:
        logos(info, 90)
    except Exception as e:
        print('logos', e)
    todo = [i for i in ipos if i.get('rhp') and str(i['rhp']).startswith('http') and (info.get(i['id']) or {}).get('v') != VER]
    order = {'open': 0, 'soon': 1, 'upcoming': 1, 'allot': 2}
    todo.sort(key=lambda i: order.get(i.get('st'), 3))
    for i in todo:
        if time.time() - start > BUDGET:
            break
        d = one(i)
        if d:
            old = info.get(i['id']) or {}
            if old.get('lgw') == d.get('web'):
                d.update({x: old[x] for x in ('lg', 'lgt', 'lgw', 'lgq', 'lgv', 'lgs', 'rlt', 'rlv') if x in old})
            info[i['id']] = d
            print('rhp', i['id'], {k: (v if k != 'about' else v[:80]) for k, v in d.items() if k not in ('v', 'at')})
    try:
        logos(info)
    except Exception as e:
        print('logos', e)
    try:
        rhp_logos(ipos, info, min(120, max(0, 280 - (time.time() - start))))
    except Exception as e:
        print('rhp logos', e)
    live_ids = {i['id'] for i in ipos}
    info = {k: v for k, v in info.items() if k in live_ids}
    with open(OUT, 'w') as f:
        json.dump(info, f, separators=(',', ':'), ensure_ascii=False)
    print('ipo info', len(info), 'of', len(ipos))


if __name__ == '__main__':
    main()
