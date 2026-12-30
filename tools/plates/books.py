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
# old British names for the British and European books ("Kestrel" is the Eurasian Kestrel there)
BRIT = {norm(k): ENG[norm(v)] for k, v in json.load(open(os.path.join(HERE, 'british_names.json'))).items() if norm(v) in ENG}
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
                    'artist': g('Artist')[:60], 'lic': g('LicenseShortName'), 'desc': (g('ObjectName') + ' . ' + g('ImageDescription'))[:3000], 'cats': [c['title'][9:] for c in p.get('categories', [])]})
    return out

def english(text, british):
    """checklist codes for English bird names found as whole phrases in a short text"""
    out = []
    for part in re.split(r'\s+-\s+|[.,;:()\[\]]|\band\b|&|\bor\b', text):
        k = norm(part)
        if len(k) < 4: continue
        if k in ENG: out.append(ENG[k])
        elif british and k in BRIT: out.append(BRIT[k])
    return out

def latin(text, limit=5):
    """checklist codes for scientific names in a text; capitals are ignored (old titles and page text often print them in capitals)"""
    out = []; seen = set()
    for m in re.finditer(r'\b([A-Za-z]{3,})[ _]([A-Za-z]{4,}(?:-[a-z]+)?)\b', text):
        g, e = m.group(1), m.group(2)
        if not (g[0].isupper()) or g.lower() in STOP or e.lower() in STOP: continue
        nm = g.capitalize() + ' ' + e.lower()
        if nm in seen: continue
        if len(seen) >= limit: break
        seen.add(nm); code = gbif_code(nm)
        if code: out.append(code)
        if len(out) >= 3: break
    return out

def birds_of(f, own, british=False):
    """checklist codes of the birds on this plate, and how they were found"""
    codes = []; how = ''
    for c in f['cats']:
        if c in own: continue
        base = re.sub(r'\s*\((illustrations|drawings|paintings|in art|museum specimens|captive|historical images)\)$', '', c).strip()
        if base.lower() in SCI: codes.append(SCI[base.lower()]); how = how or 'category'
        elif re.fullmatch(r'[A-Z][a-z]+ [a-z-]+', base):
            code = gbif_code(base)
            if code: codes.append(code); how = how or 'category, old name'
    title = re.sub(r'\.(jpe?g|png|tiff?|gif)$', '', f['t'], flags=re.I)
    plain = re.sub(r'\(\d{6,}\)|BHL\d+|\b\d+\b|John Gould|Gould|Morris|Buffon|Martinet|Dresser|improved|cropped|plate|\bpl\.|\bvol\.?|The Birds of [A-Z][a-z]+( Britain)?|birds of Europe|A history of British birds', ' ', title, flags=re.I)
    if not codes:
        codes = latin(plain); how = 'name in title' if codes else how
    if not codes:
        codes = english(plain, british); how = 'English name in title' if codes else how
    if not codes:
        # scans from the Internet Archive carry the printed page's words: the plate's own caption follows "Text Appearing After Image"
        d = f.get('desc') or ''; m = re.search(r'Text Appearing After Image:\s*(.{0,260})', d, flags=re.S); after = m.group(1) if m else ''
        m = re.search(r'Text Appearing Before Image:\s*(.*?)(?:Text Appearing After Image:|$)', d, flags=re.S); before = (m.group(1) if m else '')[-220:]
        for text, label in ((after, 'caption on the page'), (before, 'text before the plate')):
            if not text or codes: continue
            codes = latin(text, 6) or english(text.title(), british); how = label if codes else how
        if not codes:
            head = d.split('Identifier:')[0][:300]
            codes = latin(head) or english(head, british); how = 'description' if codes else how
    return list(dict.fromkeys(codes))[:3], how

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(index, note):
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    git('add', '-A'); r = git('commit', '-q', '-m', note, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-books', check=False); print('saved:', note, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    ip = os.path.join(OUT, 'index.json'); index = json.load(open(ip)) if os.path.exists(ip) else {'works': {}, 'files': {}}
    index.setdefault('seen', {}); PASS = CFG.get('pass', 2)
    print('Wikimedia Commons answered:', (fp.api(action='query', meta='siteinfo').get('query', {}).get('general', {}) or {}).get('sitename'), flush=True)
    for wk in CFG['works']:
        tag = wk['tag']; brit = bool(wk.get('british'))
        if index['works'].get(tag, {}).get('pass') == PASS: continue
        os.makedirs(os.path.join(OUT, 'bk', tag), exist_ok=True); os.makedirs(os.path.join(OUT, 'un', tag), exist_ok=True)
        cats = list(wk['cats']); own = set(cats); i = 0
        while i < len(cats) and len(cats) < 60:            # the work's own sub-folders (volumes, editions), two levels down
            if i < 12:
                for s_ in subcats(cats[i]):
                    if s_ not in own and not re.fullmatch(r'[A-Z][a-z]+( [a-z-]+)?( \(.*\))?', s_): own.add(s_); cats.append(s_)
            i += 1
        seen = {}
        for c in cats:
            for f in files(c):
                if f['t'] not in seen: seen[f['t']] = f
        known = set(index['seen'].get(tag, [])); st = {'name': wk['name'], 'total': wk['total'], 'cats': cats, 'files': len(seen), 'plates': 0, 'matched': 0, 'unmatched': 0}
        print(f"{wk['name']}: {len(cats)} folders, {len(seen)} files", flush=True)
        for t, f in seen.items():
            old = index['files'].get(t); fid = hashlib.sha1(t.encode()).hexdigest()[:10]
            if old and old.get('codes') and os.path.exists(os.path.join(OUT, 'bk', tag, fid + '.jpg')): st['plates'] += 1; st['matched'] += 1; continue
            if not old and t in known: continue                                  # looked at before: a page of text or a plain print
            if f['mime'] not in ('image/jpeg', 'image/png', 'image/tiff', 'image/gif') or not f['thumb'] or min(f['w'], f['h']) < 400: continue
            codes, how = birds_of(f, own, brit)
            if old and not codes: st['plates'] += 1; st['unmatched'] += 1; old['desc'] = f['desc'][:400]; continue      # still not matched: nothing to fetch
            im = fp.get_image(f['thumb'])
            if im is None: continue
            if not old:
                q = fp.look(im)
                if q['ink'] < 0.012 or q['texty'] > 7.5 or not q['coloured']: continue
            st['plates'] += 1
            rec = {'tag': tag, 'id': fid, 'codes': codes, 'how': how, 'y': fp.year_of(f), 'a': f['artist'], 'ow': f['w'], 'oh': f['h'], 'cats': [c for c in f['cats'] if c not in own][:5], 'desc': f['desc'][:400]}
            im = fp.trim(im); w, h = im.size
            if codes:
                nh = min(480, h); nw = round(w * nh / h)
                if nw > 760: nw = 760; nh = round(h * nw / w)
                im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'bk', tag, fid + '.jpg'), quality=82, optimize=True); rec['w'] = nw; rec['h'] = nh; st['matched'] += 1
                un = os.path.join(OUT, 'un', tag, fid + '.jpg')
                if os.path.exists(un): os.remove(un)
            else:
                nh = min(220, h); im.resize((round(w * nh / h), nh), Image.LANCZOS).save(os.path.join(OUT, 'un', tag, fid + '.jpg'), quality=70); st['unmatched'] += 1
            index['files'][t] = rec
        st['pass'] = PASS; st['done'] = True; index['works'][tag] = st; index['seen'][tag] = sorted(seen)
        print(f"  plates {st['plates']} | matched to a bird {st['matched']} | not matched {st['unmatched']} | the work has {wk['total']}", flush=True)
        save(index, f"{wk['name']}: {st['matched']} plates matched")
    print('finished:', {t: [w['plates'], w['matched']] for t, w in index['works'].items()}, flush=True)

if __name__ == '__main__':
    main()
