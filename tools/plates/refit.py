# Second pass over the plates found in the library scans (see archive.py): each plate page is fetched again, larger, and
#   - stood upright: landscape plates are bound sideways in these books. The printed lettering sits below the picture on an
#     upright plate and along the right or left edge of one lying on its side; the bird detector is the second opinion;
#   - cut to the artwork, so the bird fills the frame (margins and lettering left out);
#   - its lettering read (the bird's name is printed under every plate), as a direct check on which bird it shows.
# Results go to the branch "plates-archive":  fit/<tag>/<item>_<n>.jpg  (long side at most 640 px)  and  fit.json.
import os, sys, re, io, json, time, subprocess, urllib.request, urllib.error
import numpy as np, cv2
from PIL import Image
from concurrent.futures import ThreadPoolExecutor
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(os.path.dirname(HERE)); OUT = os.path.join(REPO, 'out-archive')
CFG = json.load(open(os.path.join(HERE, 'refit.json'))); UA = {'User-Agent': 'bird-guide build script (python-urllib)'}
import onnxruntime as ort
so = ort.SessionOptions(); so.intra_op_num_threads = 1
sess = ort.InferenceSession(os.path.join(REPO, 'yolox_tiny.onnx'), so, providers=['CPUExecutionProvider']); iname = sess.get_inputs()[0].name; INP = 416
_g, _s = [], []
for st in (8, 16, 32):
    n = INP // st; xv, yv = np.meshgrid(np.arange(n), np.arange(n)); _g.append(np.stack((xv, yv), 2).reshape(-1, 2)); _s.append(np.full((n * n, 1), st))
GRID = np.concatenate(_g, 0); STR = np.concatenate(_s, 0)
def bird(im):
    w, h = im.size; r = min(INP / w, INP / h); nw, nh = max(1, round(w * r)), max(1, round(h * r))
    pad = np.full((INP, INP, 3), 114, np.uint8); pad[:nh, :nw] = np.asarray(im.resize((nw, nh), Image.BILINEAR))
    o = sess.run(None, {iname: pad[:, :, ::-1].transpose(2, 0, 1)[None].astype(np.float32)})[0][0]
    sc = o[:, 4] * o[:, 5 + 14]; i = int(sc.argmax()); xy = (o[i, :2] + GRID[i]) * STR[i] / r; wh = np.exp(o[i, 2:4]) * STR[i] / r
    return float(sc[i]), [float(max(0, xy[0] - wh[0] / 2)), float(max(0, xy[1] - wh[1] / 2)), float(min(w, xy[0] + wh[0] / 2)), float(min(h, xy[1] + wh[1] / 2))]

def get(url, tries=4):
    wait = 3
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r: return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (404, 403, 400): return None
            time.sleep(wait); wait *= 2
        except Exception: time.sleep(wait); wait *= 2
    return None

def parts(im):
    """the page's ink, the box of its densely drawn part (the artwork), and the fine ink outside dense areas (lettering)"""
    a = np.asarray(im.convert('RGB')).astype(np.int16); h, w = a.shape[:2]
    paper = np.median(a.reshape(-1, 3)[::7], 0); ink = (np.abs(a - paper).sum(2) > 60).astype(np.float32)
    k = max(5, int(min(w, h) * 0.05)) | 1; dens = cv2.blur(ink, (k, k)); dense = (dens > 0.16).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(dense, 8); boxes = []
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]
        if area < 0.004 * w * h: continue
        if (bw < 0.07 * w and (x < 0.04 * w or x + bw > 0.96 * w)) or (bh < 0.07 * h and (y < 0.04 * h or y + bh > 0.96 * h)): continue      # shadow, gutter or the next page at the edge of the scan
        boxes.append((area, x, y, x + bw, y + bh))
    if not boxes: return ink, dens, None
    big = max(b[0] for b in boxes); keep = [b for b in boxes if b[0] >= 0.06 * big]
    return ink, dens, (min(b[1] for b in keep), min(b[2] for b in keep), max(b[3] for b in keep), max(b[4] for b in keep))

def lettering(im):
    """which side of the artwork the printed lettering is on, and how much of it lies on each side"""
    ink, dens, box = parts(im)
    if box is None: return None, {}, None
    h, w = ink.shape; x0, y0, x1, y1 = box; b = max(3, int(0.035 * min(w, h))); fine = ink * (dens < 0.16)
    mass = {'below': float(fine[y1:h - b, x0:x1].sum() / max(1, x1 - x0)), 'above': float(fine[b:y0, x0:x1].sum() / max(1, x1 - x0)),
            'right': float(fine[y0:y1, x1:w - b].sum() / max(1, y1 - y0)), 'left': float(fine[y0:y1, b:x0].sum() / max(1, y1 - y0))}
    order = sorted(mass, key=mass.get, reverse=True); top, second = mass[order[0]], mass[order[1]]
    return (order[0] if top >= 1.0 and top >= 1.7 * second else None), {k: round(v, 2) for k, v in mass.items()}, box

def read_words(im):
    try:
        import pytesseract
        g = im.convert('L'); s = 2 if max(g.size) < 1400 else 1
        if s > 1: g = g.resize((g.width * s, g.height * s), Image.LANCZOS)
        return re.sub(r'\s+', ' ', pytesseract.image_to_string(g, config='--psm 6')).strip()[:300]
    except Exception as e: return ''

def look(job):
    """first look at a plate page: where its lettering is and what the bird detector makes of it each way up"""
    tag, item, n = job; key = f'{item}_{n}'
    b = get(f'https://archive.org/download/{item}/page/n{n}_w{CFG.get("width", 1000)}.jpg')
    if not b or b[:2] != b'\xff\xd8': return key, None
    try: page = Image.open(io.BytesIO(b)).convert('RGB')
    except Exception: return key, None
    side, mass, box = lettering(page); sc = {a: bird(page.rotate(a, expand=True) if a else page) for a in (0, 90, 270)}
    return key, {'tag': tag, 'bytes': b, 'let': side, 'mass': mass, 'sc': sc}

def decide(e, vdir):
    """degrees to turn the page anticlockwise so the plate stands upright, and whether that is certain.
    Sideways plates in one volume all lie the same way (vdir). Lettering below the picture means upright; lettering along the
    side that matches the volume means sideways. Lettering on the other side is usually the shadow of the binding."""
    s = {a: e['sc'][a][0] for a in (0, 90, 270)}; m = e['mass']; below = e['let'] == 'below' and m.get('below', 0) >= 2.0
    v = vdir or (90 if s[90] >= s[270] else 270); o = 360 - v; dv = s[v] - s[0]; side_ok = e['let'] == ('right' if v == 270 else 'left') and m.get(e['let'], 0) >= 1.0
    if below and dv < 0.5: return 0, True
    if dv >= 0.15 or (side_ok and dv > -0.1): return v, bool(dv >= 0.35 or (side_ok and dv >= 0.15))
    if s[o] - s[0] >= 0.45 and s[o] - s[v] >= 0.3: return o, False
    return 0, bool(below or dv <= -0.35)

def finish(key, e, vdir):
    tag = e['tag']; page = Image.open(io.BytesIO(e['bytes'])).convert('RGB'); angle, sure = decide(e, vdir); s = {a: e['sc'][a][0] for a in (0, 90, 270)}
    im = page.rotate(angle, expand=True) if angle else page
    ink, dens, abox = parts(im); bsc, bb = e['sc'][angle]; W, H = im.size
    if abox is None: abox = (0, 0, W, H)
    x0, y0, x1, y1 = abox
    if bsc >= 0.3: x0, y0, x1, y1 = min(x0, bb[0]), min(y0, bb[1]), max(x1, bb[2]), max(y1, bb[3])
    pad = 0.03 * max(x1 - x0, y1 - y0); x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    if (x1 - x0) < 0.3 * W or (y1 - y0) < 0.3 * H: x0, y0, x1, y1 = 0, 0, W, H
    words = read_words(im.crop((0, int(y1 - pad), W, H))) if (H - y1) > 0.02 * H else ''         # the lettering under the picture
    top = read_words(im.crop((0, 0, W, int(max(y0 + pad, 0.06 * H))))) if tag == 'bu' else ''   # Buffon: the plate number is printed above the picture
    out = im.crop((int(x0), int(y0), int(round(x1)), int(round(y1)))); w, h = out.size; f = CFG.get('side', 600) / max(w, h)
    if f < 1: out = out.resize((max(1, round(w * f)), max(1, round(h * f))), Image.LANCZOS)
    os.makedirs(os.path.join(OUT, 'fit', tag), exist_ok=True); out.save(os.path.join(OUT, 'fit', tag, key + '.jpg'), quality=83, optimize=True)
    fb = None
    if bsc >= 0.3:
        g = out.size[0] / max(1, (x1 - x0)); fb = [round((bb[0] - x0) * g), round((bb[1] - y0) * g), round((bb[2] - x0) * g), round((bb[3] - y0) * g)]
    return key, {'tag': tag, 'a': angle, 'sure': bool(sure), 'let': e['let'], 'mass': e['mass'], 's': [round(s[0], 2), round(s[90], 2), round(s[270], 2)], 'w': out.size[0], 'h': out.size[1], 'bird': fb, 'bs': round(bsc, 2), 'words': words, 'top': top, 'v': 2}

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(fit, msg):
    json.dump(fit, open(os.path.join(OUT, 'fit.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    git('add', '-A'); r = git('commit', '-q', '-m', msg, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False); print('saved:', msg, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    fp = os.path.join(OUT, 'fit.json'); fit = json.load(open(fp)) if os.path.exists(fp) else {}
    index = json.load(open(os.path.join(OUT, 'index.json'))); only = set(CFG.get('tags') or []); order = {t: i for i, t in enumerate(CFG.get('first', []))}
    items = sorted(index['items'].items(), key=lambda kv: order.get(kv[1]['tag'], 99)); t0 = time.time(); total = 0
    for item, it in items:
        if only and it['tag'] not in only: continue
        if CFG.get('items') and item not in CFG['items']: continue
        jobs = [(it['tag'], item, p['n']) for p in it.get('plates', [])[:CFG.get('limit', 10 ** 6)] if fit.get(f"{item}_{p['n']}", {}).get('v') != 2]
        if not jobs: continue
        if time.time() - t0 > CFG.get('minutes', 300) * 60: print('out of time; the rest waits for the next run', flush=True); break
        with ThreadPoolExecutor(CFG.get('threads', 4)) as ex: seen = dict(ex.map(look, jobs))
        good = {k: e for k, e in seen.items() if e}
        votes = [0, 0]                                               # which way this volume's sideways plates lie
        for e in good.values():
            s0, s90, s270 = e['sc'][0][0], e['sc'][90][0], e['sc'][270][0]
            if max(s90, s270) - s0 >= 0.4 and abs(s90 - s270) >= 0.1: votes[0 if s90 > s270 else 1] += 1
        vdir = (90 if votes[0] > votes[1] else 270) if sum(votes) >= 3 and max(votes) >= 0.7 * sum(votes) else None
        with ThreadPoolExecutor(CFG.get('threads', 4)) as ex:
            for key, rec in ex.map(lambda kv: finish(kv[0], kv[1], vdir), good.items()): fit[key] = rec
        for k, e in seen.items():
            if not e: fit[k] = {'fail': 1, 'v': 2}
        total += len(jobs); turned = sum(1 for k in good if fit[k]['a']); unsure = sum(1 for k in good if not fit[k]['sure'])
        print(f"{item}: {len(good)} plates | sideways {turned} (they lie {vdir}) | unsure {unsure} | {time.time() - t0:.0f} s", flush=True)
        save(fit, f'{item}: {len(good)} plates stood upright and cut to the artwork')
    save(fit, f'Plates stood upright and cut to the artwork: {total} done')

if __name__ == '__main__':
    main()
