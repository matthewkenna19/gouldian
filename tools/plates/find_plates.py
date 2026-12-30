# Finds old illustrated plates on Wikimedia Commons for birds that have none in the guide, and photos for birds with no photo.
# Runs as a GitHub Actions job in this repository (see .github/workflows/plates.yml); results go to the branch "plates-data":
#   index.json                      what was searched and what was kept
#   wq/<code>-<n>.jpg               plates, 480 px tall
#   cph/<code>_<n>.jpg              candidate photos, 500 px wide (checked with the bird detector afterwards)
# How a plate is found: Commons keeps old pictures of a species in "Category:<Scientific name> (illustrations)". Files there are
# kept if they are public domain, dated 1930 or earlier, big enough, and not eggs, bones, specimens, stamps and the like.
# Requests are identified to Wikimedia with this site's address, sent a few per second at most, and backed off when asked.
import os, sys, re, io, json, time, html, subprocess, urllib.request, urllib.parse, urllib.error

UA = {'User-Agent': 'GouldianBirdGuide/1.0 (https://matthewkenna19.github.io/gouldian/; personal non-commercial bird guide) python-urllib'}
API = 'https://commons.wikimedia.org/w/api.php'
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.abspath(os.path.join(HERE, '..', '..')); OUT = os.path.join(REPO, 'out')
CFG = json.load(open(os.path.join(HERE, 'run.json')))
LIMIT = int(CFG.get('limit', 0)); MINUTES = float(CFG.get('minutes', 300)); GAP = float(CFG.get('gap', 0.22)); START = time.time()
last = [0.0]

def fetch(url, tries=7, timeout=60):
    """One polite request: spaced out, retried with the wait the server asks for."""
    wait = 4
    for attempt in range(tries):
        d = GAP - (time.time() - last[0])
        if d > 0: time.sleep(d)
        last[0] = time.time()
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 502, 503, 504):
                ra = e.headers.get('Retry-After'); pause = min(180, max(wait, int(ra) if ra and ra.isdigit() else 0)); wait = min(180, wait * 2)
                print('  server said', e.code, '- waiting', pause, 's', flush=True); time.sleep(pause); continue
            if e.code == 404: return None
            raise
        except Exception as e:
            time.sleep(wait); wait = min(120, wait * 2)
    raise RuntimeError('gave up on ' + url[:120])

def api(**p):
    p.update(format='json', formatversion='2', maxlag='5')
    for attempt in range(6):
        j = json.loads(fetch(API + '?' + urllib.parse.urlencode(p)))
        if 'error' in j and j['error'].get('code') == 'maxlag': time.sleep(6); continue
        return j
    return {}

strip = lambda s: re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))).strip()
ILLUS_CAT = re.compile(r'\(illustrations\)|illustrations of |\(drawings\)|\(paintings\)| in art$', re.I)
HINT = re.compile(r'Gould|Keulemans|Smit\b|Wolf\b|Audubon|Naumann|Buffon|Temminck|Ibis|PZS|Zool|Catalogue|plate|lithograph|illustrat|Novitates|Dresser|Sharpe|Shelley|Elliot|Lear\b|Levaillant|Monograph|Gr[oö]nvold|Thorburn|Fuertes|Swainson|Jardine|Reichenbach|Vieillot|Descourtilz|Schlegel|Mathews|Buller|Orbigny|Iconographia|BHL|biodivlibrary|\b1[78]\d\d\b|\b19[0-2]\d\b', re.I)
SKIP = re.compile(r'\beggs?\b|\bnests?\b|skelet|skull|\bbones?\b|anatom|(?<!Stray )\bfeathers?\b|specimen|taxiderm|stamp|\bcoins?\b|banknote|coat of arms|\blogo|\bflag|sculpt|statue|mural|graffiti|\bmaps?\b|distribution|\bicon\b|silhouette|\bheads?\b|\bfeet\b|\bfoot\b|tongue|embryo|Millot|Larousse|Naturalis Biodiversity Center - (RMNH|ZMA)|Birds and nature|sonogram|spectrogram|\.svg$|\.pdf$|\.djvu$|\.ogg$|\.mp3$|\.wav$|\.webm$|\.ogv$', re.I)
GOOD = [(6, r'Gould|Richter'), (5, r'Audubon|Keulemans|Joseph Wolf|\bWolf\b|\bSmit\b|Elliot|Edward Lear|\bLear\b|Swainson|Gr[oö]nvold|Thorburn|Fuertes'),
        (4, r'Ibis \(|\bIbis\b|PZS|Proceedings of the Zoological Society|Novitates|Catalogue of the Birds|Biologia Centrali|[Mm]onograph|Temminck|Nouveau recueil|Planches|Levaillant|Naumann|Dresser|Shelley|Seebohm|Mathews|Buller|Orbigny|Voyage|Descourtilz|Spix|Des Murs|Reichenbach|Sharpe|Sclater|Salvin|Jardine|Selby|Vieillot|Audebert|Hume|Stray Feathers|Legge|Oates|Zoological Illustrations|Exotic|Rothschild|Schlegel|Finsch|Hartlaub|Cabanis|Journal f|Zoology of|Fauna|Transactions|Birds of')]
POOR = re.compile(r'Brehm|Tierleben|Thierleben|Britannica|Collier|Encyclop|Meyers|Nordisk|Popular|Internet Archive Book Images|Illustrated London News|Dictionnaire|Home and School|Hardcastle|Banta|Bird-lore|Nature neighbors|Citizen bird|Coues|Rijksmuseum', re.I)
PD = re.compile(r'public domain|no restrictions|^PD|CC0|PDM', re.I)

def members(cat, kind):
    j = api(action='query', list='categorymembers', cmtitle='Category:' + cat, cmtype=kind, cmlimit='500', cmprop='title')
    return [m['title'] for m in j.get('query', {}).get('categorymembers', [])]

META = dict(prop='imageinfo|categories', cllimit='max', clshow='!hidden', iiprop='url|size|mime|extmetadata',
            iiextmetadatafilter='DateTimeOriginal|Artist|LicenseShortName|Credit|AttributionRequired|LicenseUrl', iiurlwidth='500')

def pages_of(j):
    out = []
    for p in j.get('query', {}).get('pages', []):
        ii = (p.get('imageinfo') or [None])[0]
        if not ii: continue
        em = ii.get('extmetadata') or {}; g = lambda k: strip((em.get(k) or {}).get('value') or '')
        out.append({'t': p['title'][5:], 'w': ii.get('width', 0), 'h': ii.get('height', 0), 'mime': ii.get('mime', ''), 'thumb': ii.get('thumburl') or '', 'date': g('DateTimeOriginal'),
                    'artist': g('Artist')[:80], 'lic': g('LicenseShortName'), 'credit': g('Credit')[:120], 'licurl': g('LicenseUrl'), 'cats': [c['title'][9:] for c in p.get('categories', [])]})
    return out

def files_in(cat, limit=60):
    return pages_of(api(action='query', generator='categorymembers', gcmtitle='Category:' + cat, gcmtype='file', gcmlimit=str(limit), **META))

def files_by_title(titles):
    out = []
    for i in range(0, len(titles), 25): out += pages_of(api(action='query', titles='|'.join(titles[i:i + 25]), **META))
    return out

def year_of(f):
    m = re.search(r'\b(1[5-9]\d\d|20[0-2]\d)\b', f['date']); return int(m.group(1)) if m else None

def plate_score(f, sci):
    """None if the file cannot be used as an old plate, otherwise a score (higher is better)."""
    text = ' | '.join([f['t'], f['artist'], f['credit']] + f['cats'])
    if f['mime'] not in ('image/jpeg', 'image/png', 'image/tiff', 'image/gif') or not f['thumb']: return None
    if min(f['w'], f['h']) < 480 or not (0.42 <= f['w'] / max(1, f['h']) <= 2.4): return None
    if SKIP.search(' | '.join([f['t']] + [c for c in f['cats'] if not c.startswith(sci)])): return None
    if not PD.search(f['lic']): return None
    y = year_of(f)
    if y is not None and y > 1930: return None
    s = 0.0
    for pts, rx in GOOD:
        if re.search(rx, text): s = pts; break
    if s == 0 and y is None: return None            # no date and no known source: cannot tell that it is old
    if s == 0: s = 2
    if POOR.search(text): s -= 3
    s += min(1.0, min(f['w'], f['h']) / 2000)
    return s

def look(img):
    """What the picture is like: share of the border that is paper, share that is drawing, whether it is coloured
    (a hue other than the paper's, or strong colour), and how much it looks like a page of text."""
    import numpy as np
    a = np.asarray(img.convert('RGB').resize((200, 200))).astype(np.float32) / 255; r, g, b = a[..., 0], a[..., 1], a[..., 2]
    mx = a.max(2); mn = a.min(2); dl = mx - mn; sat = np.where(mx > 0, dl / np.maximum(mx, 1e-6), 0)
    hue = np.where(mx == r, ((g - b) / np.maximum(dl, 1e-6)) % 6, np.where(mx == g, (b - r) / np.maximum(dl, 1e-6) + 2, (r - g) / np.maximum(dl, 1e-6) + 4)) * 60
    paper = (mx > 0.62) & (sat < 0.36); ink = ~paper; m = 8
    edge = np.concatenate([paper[:m].ravel(), paper[-m:].ravel(), paper[:, :m].ravel(), paper[:, -m:].ravel()])
    off = 0.0
    if ink.sum() > 300:
        ps = float(np.median(sat[paper])) if paper.sum() > 100 else 0.0; ph = float(np.median(hue[paper])) if paper.sum() > 100 else 0.0
        diff = np.abs(((hue - ph + 180) % 360) - 180); col = (sat > 0.2) & (mx > 0.18) & ((diff > 28) if ps > 0.05 else True); off = float(col[ink].mean())
    vivid = float(((sat > 0.45) & (mx > 0.25)).mean()); pig = 0.0
    if ink.sum() > 300 and paper.sum() > 100:     # pigment: mid-tones clearly more saturated than the paper (a brown bird on cream paper, not a black print)
        pig = float(((ink & (mx > 0.22) & (mx < 0.7)) & (sat > float(np.median(sat[paper])) + 0.15)).sum() / ink.sum())
    gray = np.asarray(img.convert('L').resize((300, max(60, round(300 * img.height / img.width))))).astype(np.float32) / 255
    h, w = gray.shape; rows = (gray < 0.55)[:, int(w * 0.1):int(w * 0.9)].mean(1) > 0.035; texty = float(np.abs(np.diff(rows.astype(int))).sum()) / h * 100
    return {'edge': float(edge.mean()), 'ink': float(ink.mean()), 'coloured': off >= 0.004 or vivid >= 0.01 or pig >= 0.15, 'rich': max(off, pig / 2), 'texty': texty}

def trim(img):
    """Cuts wide empty margins off a plate: the box of everything that differs from the paper, with a little room around it."""
    import numpy as np
    a = np.asarray(img.convert('RGB')).astype(np.int16); h, w = a.shape[:2]; m = max(3, round(min(w, h) * 0.035))
    edge = np.concatenate([a[:m].reshape(-1, 3), a[-m:].reshape(-1, 3), a[:, :m].reshape(-1, 3), a[:, -m:].reshape(-1, 3)]); bg = np.median(edge, 0)
    d = np.abs(a - bg).sum(2) > 75; d[:m] = d[-m:] = False; d[:, :m] = d[:, -m:] = False
    ys, xs = np.where(d)
    if len(xs) < 200: return img
    x0, x1 = np.percentile(xs, [0.6, 99.4]); y0, y1 = np.percentile(ys, [0.6, 99.4]); pad = 0.07 * max(x1 - x0, y1 - y0)
    x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(w, x1 + pad), min(h, y1 + pad)
    if (x1 - x0) * (y1 - y0) > 0.8 * w * h or min(x1 - x0, y1 - y0) < 0.25 * min(w, h): return img
    return img.crop((round(x0), round(y0), round(x1), round(y1)))

def get_image(url):
    from PIL import Image
    b = fetch(url)
    if not b: return None
    try: return Image.open(io.BytesIO(b)).convert('RGB')
    except Exception: return None

def redirect_of(cat):
    j = api(action='query', titles='Category:' + cat, prop='revisions', rvprop='content', rvslots='main')
    for p in j.get('query', {}).get('pages', []):
        for r in p.get('revisions', []):
            m = re.search(r'\{\{\s*(?:[Cc]ategory ?redirect|[Cc]at ?redirect|[Ss]een?cat|[Cc]atredirect)\s*\|\s*(?:1\s*=\s*)?(?:[Cc]ategory:)?([^}|]+)', (r.get('slots', {}).get('main', {}) or {}).get('content', ''))
            if m: return m.group(1).strip().replace('_', ' ')
    return None

def search_species(code, sci, alts, want_plate, want_photo):
    from PIL import Image
    rec = {'plates': [], 'photos': [], 'cat': None}
    names = [sci] + [a for a in alts if a != sci]; tried = set(); i = 0
    while i < len(names):
        nm = names[i]; i += 1
        if nm in tried: continue
        tried.add(nm)
        subs = [s[9:] for s in members(nm, 'subcat')]
        illus = [s for s in subs if ILLUS_CAT.search(s) and nm.split()[-1].lower() in s.lower()]
        cands = []; main_titles = None
        if want_plate:
            for s in illus[:2]: cands += files_in(s)
            if not cands:
                main_titles = [t[5:] for t in members(nm, 'file')]
                hits = [t for t in main_titles if HINT.search(t) and not SKIP.search(t)][:12]
                if hits: cands += files_by_title(['File:' + t for t in hits])
        if want_photo:
            if main_titles is None: main_titles = [t[5:] for t in members(nm, 'file')]
            ph = [t for t in main_titles if re.search(r'\.jpe?g$', t, re.I) and not SKIP.search(t) and not HINT.search(t)][:8]
            for f in (files_by_title(['File:' + t for t in ph]) if ph else []):
                lic = f['lic']; y = year_of(f)
                if f['mime'] != 'image/jpeg' or min(f['w'], f['h']) < 500 or not f['thumb']: continue
                if not re.search(r'^(CC BY(-SA)? \d|CC0|Public domain)', lic) or (y is not None and y < 1950): continue
                if any(re.search(r'illustration|museum|specimen|egg|art\b', c, re.I) for c in f['cats']): continue
                rec['photos'].append(f)
        if subs or main_titles or cands:
            rec['cat'] = nm
            scored = sorted(((plate_score(f, nm), f) for f in cands), key=lambda x: -(x[0] if x[0] is not None else -99))
            scored = [(s, f) for s, f in scored if s is not None]
            seen = set(); kept = []
            for s, f in scored[:4]:
                if f['t'] in seen or len(kept) == 2: continue
                seen.add(f['t']); im = get_image(f['thumb'])
                if im is None or min(im.size) < 240: continue
                q = look(im)
                # kept: a coloured drawing on paper. Left out: photos, empty pages, black-and-white prints and pages of text
                if q['edge'] < 0.5 or q['ink'] < 0.012 or not q['coloured'] or q['texty'] > 7.5: continue
                kept.append((s + min(1.0, q['rich'] * 4), f, trim(im), q['rich']))
            kept.sort(key=lambda x: -x[0])
            for k, (s2, f, im, colour) in enumerate(kept[:2]):
                w, h = im.size; nh = min(480, h); nw = round(w * nh / h)
                if nw > 760: nw = 760; nh = round(h * nw / w)
                im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'wq', f'{code}-{k}.jpg'), quality=82, optimize=True)
                rec['plates'].append({'k': k, 'w': nw, 'h': nh, 't': f['t'], 'a': f['artist'], 'y': year_of(f), 'cr': f['credit'], 'cats': f['cats'][:6], 'sc': round(s2, 1), 'col': round(colour, 2)})
            for k, f in enumerate(rec['photos'][:3]):
                im = get_image(f['thumb'])
                if im is None: continue
                im.save(os.path.join(OUT, 'cph', f'{code}_{k}.jpg'), quality=85)
                f['k'] = k
            rec['photos'] = [{'k': f['k'], 't': f['t'], 'a': f['artist'], 'lic': f['lic'], 'licurl': f['licurl'], 'w': f['w'], 'h': f['h']} for f in rec['photos'][:3] if 'k' in f]
            return rec
        if i >= len(names) and len(tried) < 3:      # nothing under this name: Commons may file the species under another one
            r = redirect_of(nm)
            if r and r not in tried: names.append(r)
    return rec

def git(*a, check=True):
    return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)

def save(index, note):
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    git('add', '-A'); r = git('commit', '-q', '-m', note, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-data', check=False)
        print('saved:', note, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    os.makedirs(os.path.join(OUT, 'wq'), exist_ok=True); os.makedirs(os.path.join(OUT, 'cph'), exist_ok=True)
    ip = os.path.join(OUT, 'index.json'); index = json.load(open(ip)) if os.path.exists(ip) else {'done': {}, 'stats': {}}
    if index.get('v') != 2:          # the rules for keeping a plate changed: start again
        for d in ('wq', 'cph'):
            for f in os.listdir(os.path.join(OUT, d)): os.remove(os.path.join(OUT, d, f))
        index = {'v': 2, 'done': {}, 'stats': {}, 'runs': 0}
    index['runs'] = index.get('runs', 0) + 1
    species = json.load(open(os.path.join(HERE, 'species.json')))
    todo = [s for s in species if s[0] not in index['done']]
    if LIMIT: todo = todo[:LIMIT]
    print('species to search now', len(todo), 'of', len(species), '| already done', len(index['done']), flush=True)
    # a first request shows at once whether Wikimedia accepts requests from here
    probe = api(action='query', meta='siteinfo'); print('Wikimedia Commons answered:', (probe.get('query', {}).get('general', {}) or {}).get('sitename'), flush=True)
    n = plates = photos = 0; t_save = time.time()
    for code, sci, alts, want_plate, want_photo in todo:
        if time.time() - START > MINUTES * 60: print('time is up for this run', flush=True); break
        try: rec = search_species(code, sci, alts, want_plate, want_photo)
        except Exception as e:
            print('  failed on', sci, '-', str(e)[:120], flush=True); continue
        index['done'][code] = {k: v for k, v in rec.items() if v}
        n += 1; plates += bool(rec['plates']); photos += bool(rec['photos'])
        if n % 25 == 0: print(n, 'searched |', plates, 'with a plate |', photos, 'with a photo |', round(time.time() - START), 's', flush=True)
        if n % 300 == 0 or time.time() - t_save > 600:
            save(index, f'Plates: {len(index["done"])} species searched'); t_save = time.time()
    index['stats'] = {'searched': len(index['done']), 'with_plate': sum(1 for v in index['done'].values() if v.get('plates')), 'with_photo': sum(1 for v in index['done'].values() if v.get('photos'))}
    save(index, f'Plates: {len(index["done"])} species searched, {index["stats"]["with_plate"]} with a plate')
    print('finished this run:', index['stats'], flush=True)
    left = sum(1 for s in species if s[0] not in index['done'])
    if left and not LIMIT and n > 0 and index['runs'] < 8 and os.environ.get('GH_TOKEN'):
        # not everything fitted in one run: start the next one (GitHub allows a job to start a workflow by hand this way)
        req = urllib.request.Request(f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/actions/workflows/plates.yml/dispatches", data=json.dumps({'ref': 'main'}).encode(),
                                     headers={'Authorization': 'Bearer ' + os.environ['GH_TOKEN'], 'Accept': 'application/vnd.github+json', 'User-Agent': 'gouldian-plates'}, method='POST')
        try: urllib.request.urlopen(req, timeout=30); print(left, 'species left: the next run has been started', flush=True)
        except Exception as e: print('could not start the next run:', e, flush=True)

if __name__ == '__main__':
    main()
