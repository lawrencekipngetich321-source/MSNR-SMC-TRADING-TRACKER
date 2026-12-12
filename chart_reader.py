"""Reads a TradingView chart (link or screenshot) into trade fields."""
import base64, io, json, os, re, urllib.request
from datetime import date, datetime, timedelta
import numpy as np
import pytesseract
from PIL import Image, ImageOps

NAMES = {"gold": "XAUUSD", "silver": "XAGUSD", "euro / u.s": "EURUSD", "british pound": "GBPUSD",
         "japanese yen": "USDJPY", "nasdaq": "NAS100", "us 100": "NAS100", "dow": "US30",
         "s&p": "SPX500", "bitcoin": "BTCUSD", "crude": "USOIL"}
# Typical USD value of a 1.0 move per 1 lot. Brokers differ: confirm yours.
MULTIPLIERS = {"XAUUSD": 100.0, "XAGUSD": 5000.0, "EURUSD": 100000.0, "GBPUSD": 100000.0, "BTCUSD": 1.0}

def fetch_link(url):
    url = url.strip()
    m = re.match(r"https://(?:www\.)?tradingview\.com/x/([A-Za-z0-9]+)/?", url)
    if m:
        code = m.group(1)
        url = f"https://s3.tradingview.com/snapshots/{code[0].lower()}/{code}.png"
    if not url.startswith("https://"):
        raise ValueError("Use an https:// chart link.")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return Image.open(io.BytesIO(r.read(10_000_000))).convert("RGB")

def _words(img, scale=3, invert=False):
    g = ImageOps.grayscale(img).resize((img.width*scale, img.height*scale), Image.LANCZOS)
    if invert:
        g = ImageOps.invert(g)
    d = pytesseract.image_to_data(g, config="--psm 11", output_type=pytesseract.Output.DICT)
    return [(t.strip(), (l+w/2)/scale, (tp+h/2)/scale) for t, l, tp, w, h in
            zip(d["text"], d["left"], d["top"], d["width"], d["height"]) if t.strip()]

def _num(t):
    t = t.replace(",", "")
    return float(t) if re.fullmatch(r"\d+(\.\d+)?", t) else None

def _fit(pts, tol):
    """Line through the most points, so a misread label is ignored."""
    best = []
    for x1, y1 in pts:
        for x2, y2 in pts:
            if x1 != x2:
                a = (y2-y1)/(x2-x1)
                inl = [(x, y) for x, y in pts if abs(y1+a*(x-x1)-y) <= tol]
                if len(inl) > len(best):
                    best = inl
    if len(best) < 3:
        return None
    return np.polyfit(*zip(*best), 1)

def _run(flags):
    idx = np.flatnonzero(flags)
    if not len(idx):
        return None
    g = max(np.split(idx, np.flatnonzero(np.diff(idx) > 4)+1), key=len)
    return int(g[0]), int(g[-1])+1

def read_local(img):
    a = np.asarray(img.convert("RGB")).astype(int)
    H, W, _ = a.shape
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    soft = (a.max(2)-a.min(2)) < 90
    axis_x = int(W*.93)
    out, notes = {}, []

    head = " ".join(t for t, *_ in _words(img.crop((0, 0, W//2, int(H*.09))), 2))
    low = head.lower()
    sym = next((v for k, v in NAMES.items() if k in low), None)
    if not sym:
        m = re.search(r"\b([A-Z]{6}|NAS100|US30|US100|SPX500)\b", head)
        sym = m.group(1) if m else None
    if sym:
        out["instrument"] = sym

    masks = {"red": soft & (r-g > 15) & (r-b > 10), "green": soft & (g-r > 15) & (g-b >= 0)}
    zones = {}
    for k, m in masks.items():
        m = m[:, :axis_x]
        rows = _run(m.sum(1) > W*.04)
        if rows and rows[1]-rows[0] > 5:
            cols = _run(m[rows[0]:rows[1]].mean(0) > .5)
            if cols:
                zones[k] = (*rows, *cols)
    if len(zones) < 2:
        return out, ["No long/short position tool found. Draw it on the chart, or enable AI reading."]
    red, grn = zones["red"], zones["green"]
    short = red[0] < grn[0]
    out["direction"] = "Short" if short else "Long"
    entry_y = (red[1]+grn[0])/2 if short else (grn[1]+red[0])/2
    stop_y, tgt_y = (red[0], grn[1]) if short else (red[1], grn[0])
    x0 = min(red[2], grn[2])
    x1 = max(red[3], grn[3])

    strip = img.crop((axis_x, 0, W, int(H*.9)))
    ticks = [(y, _num(t)) for t, _, y in _words(strip) if _num(t)]
    fit = _fit([(y, p) for y, p in ticks], tol=max(np.median([p for _, p in ticks] or [1])*.0002, 1e-4))
    sa = a[:int(H*.9), axis_x:]
    sat = (sa.max(2)-sa.min(2)) > 80
    for key, y in (("entry", entry_y), ("stop", stop_y), ("target", tgt_y)):
        est = float(np.polyval(fit, y)) if fit is not None else None
        value = est
        # Exact price from the coloured/grey axis label sitting on this level.
        lo = max(int(y)-32, 0)
        box = a[lo:int(y)+32, axis_x:]
        # Label colour must match its level: grey=entry, red=stop-loss, green=take-profit.
        br, bg, bb = box[..., 0], box[..., 1], box[..., 2]
        if key == "entry":
            filled = (box.max(2)-box.min(2) < 30) & (box.mean(2) > 90) & (box.mean(2) < 180)
        elif key == "stop":
            filled = (br-bg > 80) & (br-bb > 60)
        else:
            filled = bg-br > 60
        idx = np.flatnonzero(filled.mean(1) > .3)
        found = []
        for rows in np.split(idx, np.flatnonzero(np.diff(idx) > 1)+1):
            if len(rows) < 8:
                continue
            band = filled[rows[0]:rows[-1]+1]
            cols = np.flatnonzero(band.mean(0) > .5)
            if not len(cols):
                continue
            lab = box[rows[0]+1:rows[-1], cols[0]+2:cols[-1]-1]
            gray = Image.fromarray(lab.astype(np.uint8)).convert("L")
            for level, scale in ((170, 3), (190, 4), (210, 4), (170, 6), (190, 8)):
                text = gray.resize((gray.width*scale, gray.height*scale), Image.BICUBIC)
                text = ImageOps.expand(text.point(lambda p: 0 if p > level else 255), 20, 255)
                raw = pytesseract.image_to_string(text, config="--psm 7 -c tessedit_char_whitelist=0123456789.,").strip(" .,\n")
                parts = re.split(r"[.,]", raw)
                if raw and len(parts) > 1:  # OCR mixes up , and . : the last one is the decimal
                    v = _num("".join(parts[:-1])+"."+parts[-1])
                    if v:
                        found.append(v)
        if est is not None:
            found = [v for v in found if abs(v-est) <= abs(fit[0])*3]
            if found:
                value = max(found, key=lambda v: (found.count(v), -abs(v-est)))
        elif found:
            value = found[0]
        if not found or (est is not None and value == est):
            notes.append(f"{key.title()} was estimated from the price scale. Check it against the chart.")
        if value is not None:
            out[key] = round(value, 5)

    # Time axis: HH:MM labels plus bare day numbers marking a new day.
    top = int(H*.86)
    words = _words(img.crop((0, top, axis_x+20, int(H*.95))))
    times = sorted((x, int(t[:2])*60+int(t[3:])) for t, x, _ in words if re.fullmatch(r"\d\d:\d\d", t))
    days = [(x, int(t)) for t, x, _ in words if re.fullmatch(r"\d{1,2}", t) and 1 <= int(t) <= 31]
    near = [p for p in times if abs(p[0]-x0) < W*.12]
    tfit = _fit(near, tol=8)
    if tfit is not None:
        mins = int(round(float(np.polyval(tfit, x0))/5)*5) % 1440
        out["time"] = f"{mins//60:02d}:{mins%60:02d}"
    stamp = re.search(r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\w* (\d{1,2}), (20\d\d)", head)
    if stamp and days:
        ref = datetime.strptime(" ".join(stamp.groups()), "%b %d %Y").date()
        after = sorted(d for d in days if d[0] > x0)
        before = sorted(d for d in days if d[0] <= x0)
        day = before[-1][1] if before else after[0][1]-1
        month_end = ref if 0 < day <= ref.day else ref.replace(day=1)-timedelta(days=1)
        day = day or month_end.day
        try:
            out["date"] = date(month_end.year, month_end.month, day).isoformat()
        except ValueError:
            notes.append("Could not work out the trade date.")

    # First candle that reaches the stop or target (a hint, not a fill record).
    candle = ((a.max(2)-a.min(2)) > 90)
    for x in range(x0+2, min(x1+1, axis_x)):
        ys = np.flatnonzero(candle[int(H*.06):int(H*.88), x]) + int(H*.06)
        ys = ys[(ys > min(stop_y, tgt_y)-60) & (ys < max(stop_y, tgt_y)+60)]
        if not len(ys):
            continue
        hit_stop = ys.min() < stop_y-1 if short else ys.max() > stop_y+1
        hit_tgt = ys.max() > tgt_y+1 if short else ys.min() < tgt_y-1
        if hit_stop or hit_tgt:
            out["outcome_hint"] = "stop" if hit_stop else "target"
            break
    return out, notes

def read_ai(img, key):
    buf = io.BytesIO()
    img.save(buf, "PNG")
    prompt = ("Read this trading chart. Reply with JSON only: instrument (symbol), direction (Long/Short), "
              "entry, stop, target (numbers), date (YYYY-MM-DD of entry), time (HH:MM of entry, chart timezone). "
              "Use null for anything not visible. Never guess.")
    body = {"model": "claude-sonnet-5-5", "max_tokens": 2000, "messages": [{"role": "user", "content": [
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": base64.b64encode(buf.getvalue()).decode()}},
        {"type": "text", "text": prompt}]}]}
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", json.dumps(body).encode(),
        {"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = "".join(c.get("text", "") for c in json.load(r)["content"])
    found = json.loads(re.search(r"\{.*\}", text, re.S).group(0))
    return {k: v for k, v in found.items() if v is not None}

def read_chart(img):
    try:
        out, notes = read_local(img)
    except Exception as exc:
        out, notes = {}, [f"Local reading failed: {exc}"]
    key = os.getenv("ANTHROPIC_API_KEY")
    if key and not all(k in out for k in ("instrument", "entry", "stop", "target", "time", "date")):
        try:
            out = {**read_ai(img, key), **out}
        except Exception as exc:
            notes.append(f"AI reading failed: {exc}")
    if all(k in out for k in ("entry", "stop", "target")):
        risk, reward = abs(out["entry"]-out["stop"]), abs(out["target"]-out["entry"])
        sign = 1 if out.get("direction") == "Long" else -1
        if risk and (out["target"]-out["entry"])*sign > 0 and (out["entry"]-out["stop"])*sign > 0:
            out["rr"] = round(reward/risk, 2)
        else:
            notes.append("Levels do not match the direction. Check them.")
    return out, notes
