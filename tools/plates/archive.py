# Plates that Wikimedia Commons does not have, taken from the library scans of the books themselves on the Internet Archive
# (public-domain scans, most of them made for the Biodiversity Heritage Library). Runs as a GitHub Actions job; results go
# to the branch "plates-archive":
#   index.json                  per book: every page's kind, the words on its text pages, and every plate found
#   ia/<tag>/<item>_<n>.jpg     each coloured plate, margins trimmed, at most 480 px tall
#   probe.txt                   notes from the run
# This job only collects: it reads each book page by page, tells plates from text by looking at the page, and records the
# words on the plate and on the text pages either side. Which bird a plate shows is worked out afterwards from those words.
import os, sys, re, io, json, time, subprocess, unicodedata, urllib.request, urllib.parse, urllib.error
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import find_plates as fp          # picture checks and margin trimming
from PIL import Image
from concurrent.futures import ThreadPoolExecutor

REPO = fp.REPO; OUT = os.path.join(REPO, 'out-archive'); CFG = json.load(open(os.path.join(HERE, 'archive.json')))
UA = {'User-Agent': 'bird-guide build script (python-urllib)'}; notes = []
def note(*a):
    s = ' '.join(str(x) for x in a); print(s, flush=True); notes.append(s)

def get(url, timeout=120, tries=4):
    wait = 3
    for i in range(tries):
        try:
            time.sleep(0.2)
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 400): return None
            time.sleep(wait); wait *= 2
        except Exception: time.sleep(wait); wait *= 2
    return None

def search(q):
    u = 'https://archive.org/advancedsearch.php?' + urllib.parse.urlencode([('q', q), ('fl[]', 'identifier'), ('fl[]', 'title'), ('fl[]', 'volume'), ('fl[]', 'year'), ('fl[]', 'possible-copyright-status'), ('fl[]', 'licenseurl'), ('fl[]', 'imagecount'), ('fl[]', 'creator'), ('rows', '60'), ('output', 'json')])
    b = get(u); return (json.loads(b).get('response', {}).get('docs', []) if b else [])

def clean(t):
    t = t.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"').replace('&apos;', "'")
    t = t.replace('\u00e6', 'ae').replace('\u0153', 'oe').replace('\u00c6', 'Ae').replace('\u0152', 'Oe')      # ligatures in Latin names
    return re.sub(r'\s+', ' ', unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode()).strip()

def pages_text(item, files):
    """the words on each page, in the order the pages are shown: position k is the page the reader calls n<k>"""
    if item + '_djvu.xml' not in {f['name'] for f in files}: return None
    b = get(f'https://archive.org/download/{item}/{item}_djvu.xml', timeout=900)
    if not b: return None
    return [clean(' '.join(re.findall(r'<WORD[^>]*>([^<]*)</WORD>', ob))) for ob in b.decode('utf-8', 'replace').split('<OBJECT')[1:]]

COMMON = ('the', 'of', 'and', 'in', 'is', 'to', 'a', 'it', 'which', 'with', 'les', 'des', 'et', 'la', 'le', 'de')
def kind_of(t):
    """'text' for a page of prose (no need to look at it); 'look' for anything else"""
    w = t.lower().split()
    if len(w) < 40: return 'look'
    return 'text' if sum(w.count(s) for s in COMMON) >= max(6, len(w) * 0.07) else 'look'

def page_image(item, n):
    b = get(f'https://archive.org/download/{item}/page/n{n}_w600.jpg', tries=3)
    if not b or b[:2] != b'\xff\xd8': return None
    try: return Image.open(io.BytesIO(b)).convert('RGB')
    except Exception: return None

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(index, msg):
    json.dump(index, open(os.path.join(OUT, 'index.json'), 'w'), separators=(',', ':'), ensure_ascii=False); open(os.path.join(OUT, 'probe.txt'), 'w').write('\n'.join(notes) + '\n')
    git('add', '-A'); r = git('commit', '-q', '-m', msg, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False)
        if p.returncode != 0:                                    # the branch moved on (the second-pass job saved): take its work in and try once more
            git('pull', '-q', '--rebase', 'origin', 'plates-archive', check=False); p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False)
        print('saved:', msg, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    ip = os.path.join(OUT, 'index.json'); index = json.load(open(ip)) if os.path.exists(ip) else {}
    if index.get('v') != 2:
        index = {'v': 2, 'items': {}, 'found': {}}
        for d in ('ia', 'un'): subprocess.run(['rm', '-rf', os.path.join(OUT, d)])
    t0 = time.time()
    # the full words of a few reference books (not plates): e.g. Boddaert's table of Buffon's plates, which names each plate
    os.makedirs(os.path.join(OUT, 'text'), exist_ok=True)
    for ts in CFG.get('text_search', []):
        docs = search(ts['q']); note(f"text search {ts['q']!r}: {len(docs)} found"); index['found'][ts['q']] = [[d.get('identifier'), str(d.get('title'))[:70], str(d.get('volume')), str(d.get('year')), str(d.get('possible-copyright-status') or '')[:40], d.get('imagecount'), str(d.get('creator'))[:40]] for d in docs]
        for d in [d for d in docs if re.search(ts.get('take', '.'), str(d.get('identifier')) + ' ' + str(d.get('title')), re.I)][:ts.get('max', 4)]:
            item = d['identifier']; fpth = os.path.join(OUT, 'text', item + '.json')
            if os.path.exists(fpth): continue
            b = get(f'https://archive.org/metadata/{item}'); meta = json.loads(b) if b else {}
            text = pages_text(item, meta.get('files', []))
            if text: json.dump({'title': str((meta.get('metadata') or {}).get('title'))[:120], 'year': str((meta.get('metadata') or {}).get('year') or (meta.get('metadata') or {}).get('date')), 'pages': text}, open(fpth, 'w'), ensure_ascii=False); note(f'   words of {item}: {len(text)} pages')
        save(index, 'Reference texts')
    # the words of some pages with their place on the page, for tables that have to be read by column (e.g. Temminck's
    # "Tableau methodique", which gives the species of each numbered plate of Buffon and of Temminck)
    os.makedirs(os.path.join(OUT, 'words'), exist_ok=True)
    for wp in CFG.get('word_pages', []):
        item = wp['item']; fpth = os.path.join(OUT, 'words', f"{item}_{wp['from']}_{wp['to']}.json")
        if os.path.exists(fpth): continue
        b = get(f'https://archive.org/download/{item}/{item}_djvu.xml', timeout=900)
        if not b: note('words: no text for', item); continue
        obs = b.decode('utf-8', 'replace').split('<OBJECT')[1:]; pages = {}
        for n in range(wp['from'], min(wp['to'] + 1, len(obs))):
            pages[n] = {'head': obs[n][:300], 'words': [[c, clean(t)] for c, t in re.findall(r'<WORD coords="([\d,]+)"[^>]*>([^<]*)</WORD>', obs[n])]}
        json.dump(pages, open(fpth, 'w'), separators=(',', ':'), ensure_ascii=False); note('words:', item, len(pages), 'pages')
        save(index, 'Words with their positions: ' + item)
    for wk in CFG['works']:
        tag = wk['tag']; items = list(wk.get('items', []))
        for q in wk.get('search', []):
            docs = search(q); note(f"{wk['name']} | search {q!r}: {len(docs)} found"); index['found'][q] = [[d.get('identifier'), str(d.get('title'))[:70], str(d.get('volume')), str(d.get('year')), str(d.get('possible-copyright-status') or d.get('licenseurl') or '')[:40], d.get('imagecount'), str(d.get('creator'))[:40]] for d in docs]
            for d in docs: note('   ', d.get('identifier'), '|', str(d.get('title'))[:60], '|', d.get('volume'), '|', d.get('year'))
            if wk.get('take'): items += sorted(d['identifier'] for d in docs if re.search(wk['take'], d['identifier']))
        os.makedirs(os.path.join(OUT, 'ia', tag), exist_ok=True)
        for item in dict.fromkeys(items):
            it = index['items'].get(item, {})
            if it.get('done') and it.get('pages') and not it.get('v3'):
                kinds = list(it['kinds']); add = 0
                for n, k in enumerate(kinds):
                    if k != 'o': continue
                    t = it['heads'].get(str(n), it['heads'].get(n, ''))
                    if len(t.split()) >= 40: continue
                    im = page_image(item, n)
                    if im is None: continue
                    q = fp.look(im)
                    if q['ink'] > 0.8 or q['texty'] > 7.5 or q['ink'] < 0.02: continue
                    im = fp.trim(im); w, h = im.size; nh = min(480, h); nw = round(w * nh / h)
                    if nw > 760: nw = 760; nh = round(h * nw / w)
                    im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'ia', tag, f'{item}_{n}.jpg'), quality=82, optimize=True)
                    kinds[n] = 'u'; it['plates'].append({'n': n, 'w': nw, 'h': nh, 'cap': t[:200], 'rich': round(q['rich'], 3), 'col': False}); add += 1
                it['kinds'] = ''.join(kinds); it['plates'].sort(key=lambda p: p['n']); it['v3'] = 1
                if add: note(f'  {item}: {add} pages with little colour kept for checking'); save(index, f'{item}: {add} more to check')
            if it.get('done') and not it.get('pages') and re.search(r'not[_ ]in[_ ]copyright|public ?domain', it.get('rights', ''), re.I): it = {}      # left alone by an earlier run that did not know this wording of the library's statement
            if it.get('done'): continue
            if time.time() - t0 > CFG.get('minutes', 300) * 60: note('out of time; the rest waits for the next run'); save(index, 'Library scans: paused'); return
            b = get(f'https://archive.org/metadata/{item}')
            meta = json.loads(b) if b else {}; md = meta.get('metadata') or {}
            if not md: note('  no such book:', item); continue
            rights = ' | '.join(str(md.get(k)) for k in ('possible-copyright-status', 'licenseurl', 'rights') if md.get(k))
            if wk.get('check_rights') and not re.search(r'NOT[_ ]IN[_ ]COPYRIGHT|public ?domain', rights, re.I):      # the library's own statement that the book is out of copyright, in either spelling
                note(f'  {item}: left alone, the library does not mark it as out of copyright ({rights[:80] or "no statement"})'); index['items'][item] = {'tag': tag, 'done': True, 'v3': 1, 'pages': 0, 'kinds': '', 'heads': {}, 'plates': [], 'rights': rights[:120]}; continue
            text = pages_text(item, meta.get('files', []))
            if not text: note('  no page text for', item); index['items'][item] = {'tag': tag, 'done': True, 'pages': 0, 'kinds': '', 'heads': {}, 'plates': []}; continue
            kinds = [''] * len(text); heads = {}; plates = []; todo = []
            for n, t in enumerate(text):
                if kind_of(t) == 'text': kinds[n] = 't'; heads[n] = t[:340]
                elif n < 2 or n >= len(text) - 2: kinds[n] = 'c'                      # covers
                else: todo.append(n)
            def see(n):
                """looks at one page: blank, plate (saved) or something else"""
                t = text[n]; im = page_image(item, n)
                if im is None: return n, '?', None
                q = fp.look(im)
                if q['ink'] < 0.012: return n, 'b', None
                if q['ink'] > 0.8 or q['texty'] > 7.5 or (not q['coloured'] and (q['ink'] < 0.02 or len(t.split()) >= 40)): return n, 'o', None      # title page, plain print, endpaper
                im = fp.trim(im); w, h = im.size; nh = min(480, h); nw = round(w * nh / h)
                if nw > 760: nw = 760; nh = round(h * nw / w)
                im.resize((nw, nh), Image.LANCZOS).save(os.path.join(OUT, 'ia', tag, f'{item}_{n}.jpg'), quality=82, optimize=True)
                # 'u': little colour (a white bird on white paper, or a plain print): checked with the bird detector afterwards
                return n, ('p' if q['coloured'] else 'u'), {'n': n, 'w': nw, 'h': nh, 'cap': t[:200], 'rich': round(q['rich'], 3), 'col': bool(q['coloured'])}
            with ThreadPoolExecutor(4) as ex:
                for n, k, rec in ex.map(see, todo):
                    kinds[n] = k
                    if rec: plates.append(rec)
                    elif k == 'o': heads[n] = text[n][:340]
            plates.sort(key=lambda p: p['n'])
            index['items'][item] = {'tag': tag, 'rights': rights[:120], 'title': str(md.get('title'))[:80], 'vol': str(md.get('volume')), 'year': str(md.get('year') or md.get('date')), 'pages': len(text), 'kinds': ''.join(kinds), 'heads': heads, 'plates': plates, 'done': True, 'v3': 1}
            note(f"  {item} | {str(md.get('volume'))} | pages {len(text)} | text {kinds.count('t')} | plates {len(plates)} | blank {kinds.count('b')} | other {kinds.count('o')}")
            save(index, f'{item}: {len(plates)} plates')
    save(index, 'Library scans: done')

if __name__ == '__main__':
    main()
