# Plates that Wikimedia Commons does not have, taken from the library scans of the books themselves on the Internet Archive
# (the Biodiversity Heritage Library's public-domain scans). Runs as a GitHub Actions job; results go to the branch "plates-archive":
#   index.json                  what was looked at and what was kept
#   ia/<tag>/<item>_<leaf>.jpg  plates matched to a bird, 480 px tall
#   un/<tag>/<item>_<leaf>.jpg  plates not matched, small, for matching by eye
#   probe.txt                   notes on what each book's files look like (used to set the job up)
# A plate page is a page with only a caption on it; the bird is named by that caption or by the heading of the text page beside it.
import os, sys, re, io, json, time, gzip, subprocess, urllib.request, urllib.parse, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import find_plates as fp          # picture checks and margin trimming
import books as bk                # name matching (scientific names old and new, English names)
from PIL import Image

REPO = fp.REPO; OUT = os.path.join(REPO, 'out-archive'); CFG = json.load(open(os.path.join(HERE, 'archive.json')))
UA = {'User-Agent': 'bird-guide build script (python-urllib)'}; notes = []
def note(*a):
    s = ' '.join(str(x) for x in a); print(s, flush=True); notes.append(s)

def get(url, timeout=120, tries=4):
    wait = 3
    for i in range(tries):
        try:
            time.sleep(0.25)
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 400): return None
            time.sleep(wait); wait *= 2
        except Exception: time.sleep(wait); wait *= 2
    return None

def search(q):
    u = 'https://archive.org/advancedsearch.php?' + urllib.parse.urlencode([('q', q), ('fl[]', 'identifier'), ('fl[]', 'title'), ('fl[]', 'volume'), ('fl[]', 'year'), ('rows', '40'), ('output', 'json')])
    b = get(u); return (json.loads(b).get('response', {}).get('docs', []) if b else [])

def pages_text(item, files):
    """the words on each page, in page order: [(leaf number, text)]"""
    names = {f['name'] for f in files}
    if item + '_hocr_searchtext.txt.gz' in names:
        b = get(f'https://archive.org/download/{item}/{item}_hocr_searchtext.txt.gz', timeout=300)
        if b:
            lines = gzip.decompress(b).decode('utf-8', 'replace').split('\n'); return [(i, t) for i, t in enumerate(lines)], 'searchtext'
    if item + '_djvu.xml' in names:
        b = get(f'https://archive.org/download/{item}/{item}_djvu.xml', timeout=600)
        if b:
            out = []
            for i, ob in enumerate(b.decode('utf-8', 'replace').split('<OBJECT')[1:]):
                m = re.search(r'_(\d{4})\.djvu', ob); out.append((int(m.group(1)) if m else i, ' '.join(re.findall(r'<WORD[^>]*>([^<]*)</WORD>', ob))))
            return out, 'djvu.xml'
    return [], 'none'

PATTERNS = ['https://archive.org/download/{item}/page/n{leaf}_w600.jpg', 'https://archive.org/download/{item}/page/leaf{leaf}_w600.jpg',
            'https://iiif.archive.org/image/iiif/3/{item}%24{leaf}/full/600,/0/default.jpg', 'https://archive.org/download/{item}/page/n{leaf}_medium.jpg',
            'https://iiif.archive.org/image/iiif/2/{item}%24{leaf}/full/600,/0/default.jpg']
def page_image(item, leaf, state):
    order = ([state['p']] if 'p' in state else []) + [p for p in PATTERNS if p != state.get('p')]
    for p in order:
        b = get(p.format(item=item, leaf=leaf), tries=2)
        if b and b[:2] == b'\xff\xd8':
            try: im = Image.open(io.BytesIO(b)).convert('RGB')
            except Exception: continue
            if 'p' not in state: note('  page pictures come from:', p)
            state['p'] = p; return im
    return None

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(index, msg):
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), separators=(',', ':'), ensure_ascii=False); open(os.path.join(OUT, 'probe.txt'), 'w').write('\n'.join(notes) + '\n')
    git('add', '-A'); r = git('commit', '-q', '-m', msg, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False); print('saved:', msg, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    ip = os.path.join(OUT, 'index.json'); index = json.load(open(ip)) if os.path.exists(ip) else {'items': {}, 'plates': {}}
    probe = CFG.get('mode') == 'probe'
    for wk in CFG['works']:
        tag = wk['tag']; brit = bool(wk.get('british')); items = list(wk.get('items', []))
        for q in wk.get('search', []):
            docs = search(q); note(f"{wk['name']} | search {q!r}: {len(docs)} found")
            for d in docs[:25]: note('   ', d.get('identifier'), '|', str(d.get('title'))[:60], '|', d.get('volume'), '|', d.get('year'))
            if wk.get('take_search'): items += [d['identifier'] for d in docs if re.search(wk['take_search'], d['identifier'])]
        os.makedirs(os.path.join(OUT, 'ia', tag), exist_ok=True); os.makedirs(os.path.join(OUT, 'un', tag), exist_ok=True)
        for item in dict.fromkeys(items):
            if index['items'].get(item, {}).get('done') and not probe: continue
            b = get(f'https://archive.org/metadata/{item}')
            if not b: note('  no such item:', item); continue
            meta = json.loads(b); files = meta.get('files', []); md = meta.get('metadata', {})
            note(f"  {item} | {str(md.get('title'))[:50]} | {md.get('volume')} | files: " + ', '.join(sorted({f['name'].replace(item, '*') for f in files if re.search(r'(djvu\.(xml|txt)|hocr|searchtext|scandata|jp2\.zip)', f['name'])})))
            pages, how = pages_text(item, files); note(f'    text from {how}: {len(pages)} pages')
            if not pages: continue
            words = [(leaf, len(t.split()), t) for leaf, t in pages]
            cand = [i for i, (leaf, n, t) in enumerate(words) if 1 <= n <= wk.get('max_words', 45)]
            note(f'    pages with only a few words (possible plates): {len(cand)}')
            if probe:
                for i in cand[:14]: note('      leaf', words[i][0], '|', words[i][2][:90].replace('\n', ' '), '|| next:', (words[i + 1][2][:70] if i + 1 < len(words) else '').replace('\n', ' '))
            state = {}; kept = un = 0; limit = 6 if probe else 10000
            for i in cand[:limit]:
                leaf, n, text = words[i]; key = f'{item}_{leaf}'
                if key in index['plates'] and not probe: continue
                im = page_image(item, leaf, state)
                if im is None: continue
                q = fp.look(im)
                if q['ink'] < 0.012 or q['texty'] > 7.5 or not q['coloured']: continue          # a title page, a blank or a page of text
                nxt = words[i + 1][2][:400] if i + 1 < len(words) else ''; prv = words[i - 1][2][:400] if i else ''
                codes = bk.latin(text, 6) or bk.english(text.title(), brit); how2 = 'caption' if codes else ''
                if not codes: codes = bk.latin(nxt[:260], 6) or bk.english(nxt[:120].title(), brit); how2 = 'heading of the next page' if codes else ''
                if not codes: codes = bk.latin(prv[:260], 6) or bk.english(prv[:120].title(), brit); how2 = 'heading of the page before' if codes else ''
                codes = list(dict.fromkeys(codes))[:2]
                rec = {'tag': tag, 'item': item, 'leaf': leaf, 'codes': codes, 'how': how2, 'cap': text[:120], 'next': nxt[:120]}
                im = fp.trim(im); w, h = im.size
                if codes:
                    nh = min(480, h); nw = round(w * nh / h)
                    if nw > 760: nw = 760; nh = round(h * nw / w)
                    im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'ia', tag, key + '.jpg'), quality=82, optimize=True); rec['w'] = nw; rec['h'] = nh; kept += 1
                else:
                    nh = min(220, h); im.resize((round(w * nh / h), nh), Image.LANCZOS).save(os.path.join(OUT, 'un', tag, key + '.jpg'), quality=70); un += 1
                index['plates'][key] = rec
                if probe: note('      leaf', leaf, 'is a plate | matched to', codes, how2)
            note(f'    plates matched to a bird {kept} | not matched {un}')
            index['items'][item] = {'tag': tag, 'pages': len(pages), 'cand': len(cand), 'matched': kept, 'unmatched': un, 'done': not probe}
            save(index, f'{item}: {kept} plates')
    save(index, 'Library scans: ' + ('probe' if probe else 'done'))

if __name__ == '__main__':
    main()
