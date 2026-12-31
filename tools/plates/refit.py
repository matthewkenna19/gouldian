# Second pass over the plates found in the library scans (see archive.py): each plate page is fetched again, larger, and (version 3:
# the artwork is cut out as it lies; which way up it goes is decided afterwards from the evidence recorded in fit.json)
#   - stood upright: landscape plates are bound sideways in these books. The printed lettering sits below the picture on an
#     upright plate and along the right or left edge of one lying on its side; the bird detector is the second opinion;
#   - cut to the artwork, so the bird fills the frame (margins and lettering left out);
#   - its lettering read (the bird's name is printed under every plate), as a direct check on which bird it shows.
# Results go to the branch "plates-archive":  fit/<tag>/<item>_<n>.jpg  (long side at most 640 px)  and  fit.json.
import os, sys, re, io, json, time, subprocess, urllib.request, urllib.error
os.environ['OMP_THREAD_LIMIT'] = '1'          # the text reader must not start several threads of its own in each of ours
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

def text_lines(im, box):
    """Words show up as small thin blobs, longer along the line of text. Returns the total length of level blobs and of upright
    blobs outside the artwork, and where the upright ones lie (share of them to the right of the artwork's middle)."""
    a = np.asarray(im.convert('RGB')).astype(np.int16); h, w = a.shape[:2]
    paper = np.median(a.reshape(-1, 3)[::7], 0); ink = (np.abs(a - paper).sum(2) > 60).astype(np.uint8)
    f = max(1.0, min(w, h) / 420.0); k = max(5, int(min(w, h) * 0.05)) | 1; dens = cv2.blur(ink.astype(np.float32), (k, k))
    words = cv2.dilate(ink, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)), iterations=max(1, round(f)))
    n, lab, stats, cen = cv2.connectedComponentsWithStats(words, 8); lev = up = 0.0; right = 0; nu = 0; mid = (box[0] + box[2]) / 2 if box else w / 2
    for i in range(1, n):
        x, y, bw, bh, area = stats[i]; lo, hi = min(bw, bh), max(bw, bh)
        if not (2 * f <= lo <= 11 * f and 9 * f <= hi <= 90 * f and hi >= 2.2 * lo and area >= 0.4 * bw * bh): continue
        cx, cy = int(cen[i][0]), int(cen[i][1])
        if dens[cy, cx] > 0.2 or cx < 0.03 * w or cx > 0.97 * w or cy < 0.03 * h or cy > 0.97 * h: continue
        if bw >= bh: lev += hi / f
        else: up += hi / f; nu += 1; right += cx > mid
    return round(lev), round(up), (round(right / nu, 2) if nu else None)

def read_words(im, lang='eng'):
    try:
        import pytesseract
        g = im.convert('L'); s = 2 if max(g.size) < 1400 else 1
        if s > 1: g = g.resize((g.width * s, g.height * s), Image.LANCZOS)
        return re.sub(r'\s+', ' ', pytesseract.image_to_string(g, lang=lang, config='--psm 6')).strip()[:300]
    except Exception as e: return ''

def read_digits(im):
    try:
        import pytesseract
        g = im.convert('L'); g = g.resize((g.width * 3, g.height * 3), Image.LANCZOS)
        return re.sub(r'\s+', ' ', pytesseract.image_to_string(g, config='--psm 11 -c tessedit_char_whitelist=0123456789')).strip()[:60]
    except Exception as e: return ''

def one(job):
    """One plate page: the artwork is cut out as it lies on the page (it is stood upright afterwards, from the evidence
    recorded here: where the lettering is, which way it runs, what it says read each way, and the bird detector's view)."""
    tag, item, n = job; key = f'{item}_{n}'
    b = get(f'https://archive.org/download/{item}/page/n{n}_w{CFG.get("width", 1000)}.jpg')
    if not b or b[:2] != b'\xff\xd8': return key, None
    try: page = Image.open(io.BytesIO(b)).convert('RGB')
    except Exception: return key, None
    W, H = page.size; side, mass, box = lettering(page)
    if box is None: box = (0, 0, W, H)
    x0, y0, x1, y1 = box; pad = 0.03 * max(x1 - x0, y1 - y0); x0, y0, x1, y1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    if (x1 - x0) < 0.3 * W or (y1 - y0) < 0.3 * H: x0, y0, x1, y1 = 0, 0, W, H
    lev, up, right = text_lines(page, box)
    s = {a: bird(page.rotate(a, expand=True) if a else page)[0] for a in (0, 90, 270)}
    words = {}                                                   # the lettering beside the artwork, read as it would run on an upright plate
    lang = 'fra+eng' if tag in ('bu', 'te', 'vg', 'di', 'lh') else 'eng'      # works lettered in French
    # each strip takes in at least the outer quarter of the page, so that lettering printed close under the picture (inside the
    # box found for the artwork) is read as well
    words['below'] = read_words(page.crop((0, int(min(y1 - pad, 0.75 * H)), W, H)), lang)
    words['right'] = read_words(page.crop((int(min(x1 - pad, 0.75 * W)), 0, W, H)).rotate(270, expand=True), lang)
    words['left'] = read_words(page.crop((0, 0, int(max(x0 + pad, 0.25 * W)), H)).rotate(90, expand=True), lang)
    if tag == 'bu': words['above'] = read_words(page.crop((0, 0, W, int(max(y0 + pad, 0.2 * H)))), lang)      # Buffon: the plate number is printed above the picture
    if tag == 'te':                                              # Temminck: a small plate number in the top corner, right or left
        words['above'] = read_words(page.crop((0, 0, W, int(max(y0 + pad, 0.2 * H)))), lang)
        words['num'] = ' | '.join(read_digits(page.crop(b)) for b in ((int(0.5 * W), 0, W, int(0.2 * H)), (0, 0, int(0.5 * W), int(0.2 * H))))
    out = page.crop((int(x0), int(y0), int(round(x1)), int(round(y1)))); w, h = out.size; f = CFG.get('side', 600) / max(w, h)
    if f < 1: out = out.resize((max(1, round(w * f)), max(1, round(h * f))), Image.LANCZOS)
    os.makedirs(os.path.join(OUT, 'fit', tag), exist_ok=True); out.save(os.path.join(OUT, 'fit', tag, key + '.jpg'), quality=83, optimize=True)
    return key, {'tag': tag, 'v': 3, 'let': side, 'mass': mass, 'lev': lev, 'up': up, 'right': right, 's': [round(s[0], 2), round(s[90], 2), round(s[270], 2)], 'w': out.size[0], 'h': out.size[1],
                 'box': [round(x0 / W, 3), round(y0 / H, 3), round(x1 / W, 3), round(y1 / H, 3)], 'words': words}

def git(*a, check=True): return subprocess.run(['git', '-C', OUT] + list(a), check=check, capture_output=True, text=True)
def save(fit, msg):
    json.dump(fit, open(os.path.join(OUT, 'fit.json'), 'w'), separators=(',', ':'), ensure_ascii=False)
    git('add', '-A'); r = git('commit', '-q', '-m', msg, check=False)
    if r.returncode == 0:
        p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False)
        if p.returncode != 0:                                    # the branch moved on (another job saved): take its work in and try once more
            git('pull', '-q', '--rebase', 'origin', 'plates-archive', check=False); p = git('push', '-q', 'origin', 'HEAD:plates-archive', check=False)
        print('saved:', msg, '' if p.returncode == 0 else '| push failed: ' + p.stderr[-200:], flush=True)

def main():
    fp = os.path.join(OUT, 'fit.json'); fit = json.load(open(fp)) if os.path.exists(fp) else {}
    index = json.load(open(os.path.join(OUT, 'index.json'))); jobs = []; only = set(CFG.get('tags') or []); order = {t: i for i, t in enumerate(CFG.get('first', []))}
    for item, it in sorted(index['items'].items(), key=lambda kv: order.get(kv[1]['tag'], 99)):
        if only and it['tag'] not in only: continue
        if CFG.get('items') and item not in CFG['items']: continue
        for p in it.get('plates', [])[:CFG.get('limit', 10 ** 6)]:
            rec = fit.get(f"{item}_{p['n']}", {})
            if rec.get('v') != 3 or (CFG.get('need') and not rec.get('fail') and CFG['need'] not in (rec.get('words') or {})): jobs.append((it['tag'], item, p['n']))
    kp = os.path.join(HERE, 'refit_keys.json')
    if os.path.exists(kp) and CFG.get('keys'):                  # do the plates that are shown in the app first; the rest on a later run
        want = json.load(open(kp)); rank = {k: i for i, k in enumerate(want.get('first', []) + (want.get('then', []) if CFG['keys'] == 'all' else []))}
        jobs = sorted([j for j in jobs if f'{j[1]}_{j[2]}' in rank], key=lambda j: rank[f'{j[1]}_{j[2]}'])
    print('plates to do:', len(jobs), flush=True); t0 = time.time(); done = 0
    with ThreadPoolExecutor(CFG.get('threads', 4)) as ex:
        def safe(job):
            try: return one(job)
            except Exception as e: print('failed on', job, str(e)[:120], flush=True); return f'{job[1]}_{job[2]}', None
        for key, rec in ex.map(safe, jobs):
            fit[key] = rec or {'fail': 1, 'v': 3}; done += 1
            if done % 150 == 0: save(fit, f'Plates cut to the artwork, lettering read: {done} of {len(jobs)}'); print(done, f'{time.time() - t0:.0f} s', flush=True)
            if time.time() - t0 > CFG.get('minutes', 300) * 60: break
    save(fit, f'Plates cut to the artwork, lettering read: {done} done')

if __name__ == '__main__':
    main()
