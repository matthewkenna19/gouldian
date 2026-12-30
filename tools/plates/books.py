# Goes through the famous plate books on Wikimedia Commons one plate at a time (Gould's works, Buffon's Planches enluminées,
# Morris's British Birds), matches every plate to its bird, and saves the plates and a full account of what was found.
# Runs as a GitHub Actions job (see .github/workflows/plate-books.yml); results go to the branch "plates-books":
#   index.json                 per work: files seen, plates among them, plates matched to a bird, plates not matched (with why)
#   bk/<tag>/<id>.jpg          matched plates, 480 px tall
#   un/<tag>/<id>.jpg          unmatched plates, small, so they can be matched by eye
# A plate is matched to a bird by, in order: a species category on the file; a scientific name in its title or description
# (old names are looked up in GBIF, which knows most synonyms); an English name that is exactly a name in the checklist.
import os, sys, re, io, json, time, hashlib, subprocess, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import find_plates as fp          # the polite fetch, the picture checks and the margin trimming are shared with the other search
from PIL import Image

REPO = fp.REPO; OUT = os.path.join(REPO, 'out-books'); CFG = json.load(open(os.path.join(HERE, 'books.json')))
WORLD = json.load(open(os.path.join(REPO, 'world.json'))); GB = json.load(open(os.path.join(REPO, 'gbif.json')))
SCI = {w[2].lower(): w[0] for w in WORLD}
norm = lambda s: re.sub(r'[^a-z]', '', s.lower().replace('gray', 'grey'))
ENG = {}
for w in WORLD: ENG.setdefault(norm(w[1]), w[0])
BINOM = re.compile(r'\b([A-Z][a-z]{2,})[ _]([a-z]{3,}(?:-[a-z]+)?)\b')
STOP = {'the', 'and', 'from', 'with', 'plate', 'birds', 'bird', 'gould', 'john', 'vol', 'volume', 'file', 'page', 'illustration', 'male', 'female', 'adult', 'young', 'history', 'natural', 'monograph', 'british', 'europe', 'asia', 'australia', 'guinea', 'himalaya', 'planches', 'tab', 'fig'}
gcache = {}

def plain_get(url, timeout=40):
    """a request to a service other than Wikimedia: sent without the site's address (only Wikimedia asked to be told who is calling)"""
    import urllib.request
    for attempt in range(3):
        try:
            time.sleep(0.05)
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'bird-guide build script (python-urllib)'}), timeout=timeout) as r: return r.read()
        except Exception: time.sleep(2 + attempt * 3)
    raise RuntimeError('no answer')

def gbif_code(name):
    """checklist code for a scientific name, old names included, or None"""
    k = name.lower()
    if k in SCI: return SCI[k]
    if k in gcache: return gcache[k]
    code = None
    try:
        j = json.loads(plain_get('https://api.gbif.org/v1/species/match?' + urllib.parse.urlencode({'name': name, 'kingdom': 'Animalia', 'class': 'Aves'})))
        ok = j.get('class') == 'Aves' and j.get('rank') in ('SPECIES', 'SUBSPECIES') and (j.get('matchType') == 'EXACT' or (j.get('matchType') == 'FUZZY' and j.get('confidence', 0) >= 95))
        if ok and j.get('speciesKey'):
            v = GB.get(str(j['speciesKey'])); code = v if isinstance(v, str) else (v[0] if v else None)
            if not code and j.get('species') and j['species'].lower() in SCI: code = SCI[j['species'].lower()]
    except Exception: pass
    gcache[k] = code; return code

def all_pages(**p):
    """a query with every continuation followed; pages merged by id"""
    pages = {}; cont = {}
    for _ in range(60):
        j = fp.api(action='query', **p, **cont)
        for pg in j.get('query', {}).get('pages', []):
            cur = pages.setdefault(pg.get('pageid', pg.get('title')), pg)
            if cur is not pg:
                if pg.get('categories'): cur.setdefault('categories', []).extend(pg['categories'])
                if pg.get('imageinfo') and not cur.get('imageinfo'): cur['imageinfo'] = pg['imageinfo']
        if 'continue' not in j: break
        cont = j['continue']
    return list(pages.values())

def subcats(cat):
    return [m['title'][9:] for m in fp.api(action='query', list='categorymembers', cmtitle='Category:' + cat, cmtype='subcat', cmlimit='500', cmprop='title').get('query', {}).get('categorymembers', [])]

def files(cat):
    out = []
    for p in all_pages(generator='categorymembers', gcmtitle='Category:' + cat, gcmtype='file', gcmlimit='100', prop='imageinfo|categories', cllimit='max', clshow='!hidden',
                       iiprop='url|size|mime|extmetadata', iiextmetadatafilter='DateTimeOriginal|Artist|LicenseShortName|ImageDescription|ObjectName', iiurlwidth='500'):
        ii = (p.get('imageinfo') or [None])[0]
        if not ii: continue
        em = ii.get('extmetadata') or {}; g = lambda k: fp.strip((em.get(k) or {}).get('value') or '')
        out.append({'t': p['title'][5:], 'w': ii.get('width', 0), 'h': ii.get('height', 0), 'mime': ii.get('mime', ''), 'thumb': ii.get('thumburl') or '', 'date': g('DateTimeOriginal'),
                    'artist': g('Artist')[:60], 'lic': g('LicenseShortName'), 'desc': (g('ObjectName') + ' ' + g('ImageDescription'))[:400], 'cats': [c['title'][9:] for c in p.get('categories', [])]})
    return out

def birds_of(f, own):
    """checklist codes of the birds on this plate, and how they were found"""
    codes = []; how = ''
    for c in f['cats']:
        if c in own: continue
        base = re.sub(r'\s*\((illustrations|drawings|paintings|in art|museum specimens|captive)\)$', '', c).strip()
        if base.lower() in SCI: codes.append(SCI[base.lower()]); how = how or 'category'
        elif re.fullmatch(r'[A-Z][a-z]+ [a-z-]+', base):
            code = gbif_code(base)
            if code: codes.append(code); how = how or 'category, old name'
    if not codes:
        seen = set()
        for m in BINOM.finditer(re.sub(r'\.(jpe?g|png|tiff?|gif)$', '', f['t'], flags=re.I) + ' . ' + f['desc']):
            nm = f'{m.group(1)} {m.group(2)}'
            if m.group(1).lower() in STOP or m.group(2) in STOP or nm in seen or len(seen) >= 6: continue
            seen.add(nm); code = gbif_code(nm)
            if code: codes.append(code); how = how or 'name in title'
            if len(codes) >= 3: break
    if not codes:
        t = re.sub(r'\.(jpe?g|png|tiff?|gif)$', '', f['t'], flags=re.I); t = re.sub(r'\(.*?\)|\d+|Gould|Morris|Buffon|Martinet|plate|pl\.|vol\.?', ' ', t, flags=re.I)
        for part in re.split(r'\s+-\s+|,|;|\band\b|&', t):
            k = norm(part)
            if len(k) >= 5 and k in ENG: codes.append(ENG[k]); how = how or 'English name'
    return list(dict.fromkeys(codes)), how

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(index, note):
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    git('add', '-A'); r = git('commit', '-q', '-m', note, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-books', check=False); print('saved:', note, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    ip = os.path.join(OUT, 'index.json'); index = json.load(open(ip)) if os.path.exists(ip) else {'works': {}, 'files': {}}
    if index.get('v') != CFG.get('v', 1): index = {'v': CFG.get('v', 1), 'works': {}, 'files': {}}
    print('Wikimedia Commons answered:', (fp.api(action='query', meta='siteinfo').get('query', {}).get('general', {}) or {}).get('sitename'), flush=True)
    for wk in CFG['works']:
        tag = wk['tag']
        if index['works'].get(tag, {}).get('done'): continue
        os.makedirs(os.path.join(OUT, 'bk', tag), exist_ok=True); os.makedirs(os.path.join(OUT, 'un', tag), exist_ok=True)
        cats = list(wk['cats']); own = set(cats); i = 0
        while i < len(cats) and len(cats) < 60:            # the work's own sub-folders (volumes, editions), two levels down
            if i < 12:
                for s in subcats(cats[i]):
                    if s not in own and not re.fullmatch(r'[A-Z][a-z]+( [a-z-]+)?( \(.*\))?', s): own.add(s); cats.append(s)
            i += 1
        seen = {}; n_files = 0
        for c in cats:
            for f in files(c):
                n_files += 1
                if f['t'] not in seen: seen[f['t']] = f
        st = {'name': wk['name'], 'total': wk['total'], 'cats': cats, 'files': len(seen), 'plates': 0, 'matched': 0, 'unmatched': 0}
        print(f"{wk['name']}: {len(cats)} folders, {len(seen)} files", flush=True)
        for t, f in seen.items():
            if f['mime'] not in ('image/jpeg', 'image/png', 'image/tiff', 'image/gif') or not f['thumb'] or min(f['w'], f['h']) < 400: continue
            im = fp.get_image(f['thumb'])
            if im is None: continue
            q = fp.look(im)
            if q['ink'] < 0.012 or q['texty'] > 7.5 or not q['coloured']: continue       # a page of text, a blank or a plain print: not a plate
            st['plates'] += 1; codes, how = birds_of(f, own); fid = hashlib.sha1(t.encode()).hexdigest()[:10]
            rec = {'tag': tag, 'id': fid, 'codes': codes, 'how': how, 'y': fp.year_of(f), 'a': f['artist'], 'ow': f['w'], 'oh': f['h'], 'cats': [c for c in f['cats'] if c not in own][:5], 'desc': f['desc'][:140]}
            im = fp.trim(im); w, h = im.size
            if codes:
                nh = min(480, h); nw = round(w * nh / h)
                if nw > 760: nw = 760; nh = round(h * nw / w)
                im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'bk', tag, fid + '.jpg'), quality=82, optimize=True); rec['w'] = nw; rec['h'] = nh; st['matched'] += 1
            else:
                nh = min(220, h); im.resize((round(w * nh / h), nh), Image.LANCZOS).save(os.path.join(OUT, 'un', tag, fid + '.jpg'), quality=70); st['unmatched'] += 1
            index['files'][t] = rec
        st['done'] = True; index['works'][tag] = st
        print(f"  plates {st['plates']} | matched to a bird {st['matched']} | not matched {st['unmatched']} | the work has {wk['total']}", flush=True)
        save(index, f"{wk['name']}: {st['matched']} plates matched")
    print('finished:', {t: [w['plates'], w['matched']] for t, w in index['works'].items()}, flush=True)

if __name__ == '__main__':
    main()
