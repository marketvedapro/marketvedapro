"""Copies the app into alpha-out/ for the Alpha address. Run from the repository's top folder."""
import json, re, shutil, os
OUT = 'alpha-out'
shutil.rmtree(OUT, ignore_errors=True); os.makedirs(OUT)
for f in ['index.html', 'welcome.html', '404.html', 'pwa.js', 'sw.js', 'manifest.webmanifest', 'favicon.ico']: shutil.copy(f, OUT)
for d in ['fonts', 'icons', 'src', 'privacy', 'alpha-data']:
    if os.path.isdir(d): shutil.copytree(d, f'{OUT}/{d}')
def edit(name, pairs):
    p = f'{OUT}/{name}'; s = open(p, encoding='utf-8').read()
    for a, b in pairs:
        assert s.count(a) == 1, (name, a, s.count(a)); s = s.replace(a, b)
    open(p, 'w', encoding='utf-8').write(s); return s
s = edit('index.html', [("const DS='https://marketvedapro-data.vanapalli-veerasankar-927.workers.dev';", "const DS=location.origin+'/svc';"),
    ('<head>', '<head>\n<meta name="robots" content="noindex,nofollow">')])
edit('sw.js', [("const V = 'marketvedapro-", "const V = 'mvp-alpha-")])
m = json.load(open('manifest.webmanifest', encoding='utf-8')); m['name'] = 'MarketVedaPro Alpha'; m['short_name'] = 'MV Alpha'
for k in ('id', 'related_applications', 'prefer_related_applications'): m.pop(k, None)
json.dump(m, open(f'{OUT}/manifest.webmanifest', 'w', encoding='utf-8'), ensure_ascii=False)
paths = sorted(set(re.findall(r"DS\s*\+\s*['`](/[a-z/]+)|DS\}(/[a-z/]+)", s)))
paths = sorted({a or b for a, b in paths} | set(re.findall(r"dsGet\(['`](/[a-z/]+)", s)))
keep = [p for p in paths if not p.startswith('/push') and p not in ('/fb', '/v', '/active')]
w = open('alpha-site/worker.js', encoding='utf-8').read().replace('__PATHS__', json.dumps(keep)); assert '__PATHS__' not in w
open('alpha-site/worker.js', 'w', encoding='utf-8').write(w)
print('passes on', keep)
