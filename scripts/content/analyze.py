"""Analyse jeder Datei, bevor geschnitten wird.

Ergebnis je Datei (dict):
  kind        'photo' | 'video'
  w, h        Pixelmaß (nach Drehung)
  duration    Sekunden (Video)
  hdr         True bei iPhone-HDR (wird im Schnitt auf SDR gebracht)
  split       None | 'v' (Collage links/rechts, z. B. Vorher-Nachher) | 'h' (oben/unten)
  split_at    Lage der Trennlinie (0..1)
  focus       (fx, fy) – Schwerpunkt der Bilddetails (0..1), danach richtet sich der Ausschnitt
  moments     Video: beste Startzeitpunkte (scharf, mit Bewegung, nicht schwarz), absteigend gut
  score       Gesamtqualität (Schärfe/Helligkeit) – schwache Dateien werden nach hinten sortiert
  usable      False bei schwarz/leer/unscharf/defekt
  text        True, wenn im Bild lesbarer Text steht (kommt nie ins Raster, höchstens einzeln im Vollbild)
"""
import os
import json
import subprocess

import numpy as np

AW = 192  # Analysebreite in Pixeln (klein = schnell)


def _probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,color_transfer:stream_side_data=rotation:stream_tags=rotate:format=duration",
                          "-of", "json", path], stdout=subprocess.PIPE, universal_newlines=True, timeout=30).stdout
    j = json.loads(out or "{}")
    st = (j.get("streams") or [{}])[0]
    w, h = int(st.get("width") or 0), int(st.get("height") or 0)
    rot = 0
    for sd in st.get("side_data_list") or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    rot = rot or int((st.get("tags") or {}).get("rotate") or 0)
    if abs(rot) % 180 == 90:
        w, h = h, w
    return w, h, float((j.get("format") or {}).get("duration") or 0), st.get("color_transfer", "")


def _frame(path, t, is_photo, w, h):
    ah = max(8, int(round(AW * h / max(w, 1))))
    cmd = ["ffmpeg", "-v", "error"] + ([] if is_photo else ["-ss", f"{t:.2f}"]) + [
        "-i", path, "-frames:v", "1", "-vf", f"scale={AW}:{ah}", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout
    if len(raw) < AW * ah:
        return None
    return np.frombuffer(raw[:AW * ah], dtype=np.uint8).reshape(ah, AW).astype(np.float32)


def _sharp(g):
    lap = g[1:-1, 1:-1] * 4 - g[:-2, 1:-1] - g[2:, 1:-1] - g[1:-1, :-2] - g[1:-1, 2:]
    return float(lap.var())


def _split(g):
    """Sucht eine durchgehende, gerade Trennlinie im mittleren Bereich (Collage)."""
    h, w = g.shape
    best = (None, 0.0, 0.0)
    # senkrechte Linie: großer Helligkeitssprung zwischen Nachbarspalten über fast die ganze Höhe
    dx = np.abs(np.diff(g, axis=1))
    cols = (dx > 18).mean(axis=0)
    for x in range(int(w * 0.25), int(w * 0.75)):
        if cols[x] > 0.55 and cols[x] > 3 * np.median(cols):
            if cols[x] > best[1]:
                best = ("v", float(cols[x]), (x + 1) / w)
    dy = np.abs(np.diff(g, axis=0))
    rows = (dy > 18).mean(axis=1)
    for y in range(int(h * 0.25), int(h * 0.75)):
        if rows[y] > 0.55 and rows[y] > 3 * np.median(rows) and rows[y] > best[1]:
            best = ("h", float(rows[y]), (y + 1) / h)
    if best[0] is None:
        # schmale einfarbige Trennfuge zwischen zwei Bildern (Instagram-Collage)
        rs, cs = g.std(axis=1), g.std(axis=0)
        for y in range(int(h * 0.2), int(h * 0.8)):
            if rs[y] < 4 and np.median(rs[max(0, y - 12):y - 2]) > 14 and np.median(rs[y + 3:y + 13]) > 14:
                return "h", (y + 1) / h
        for x in range(int(w * 0.2), int(w * 0.8)):
            if cs[x] < 4 and np.median(cs[max(0, x - 12):x - 2]) > 14 and np.median(cs[x + 3:x + 13]) > 14:
                return "v", (x + 1) / w
    return best[0], best[2]


def _borders(g):
    """Einfarbige Ränder (Balken oben/unten/seitlich, z. B. bei Screenshots) → Anteil, der weg muss (oben, unten, links, rechts)."""
    h, w = g.shape
    def run(lines):
        n = 0
        for ln in lines:
            if ln.std() < 5:
                n += 1
            else:
                break
        return n
    top = run(g[k] for k in range(h))
    bottom = run(g[h - 1 - k] for k in range(h))
    left = run(g[:, k] for k in range(w))
    right = run(g[:, w - 1 - k] for k in range(w))
    out = [top / h, bottom / h, left / w, right / w]
    return [x + 0.01 if x > 0.015 else 0.0 for x in out]


def _focus(g):
    gy, gx = np.gradient(g)
    m = np.hypot(gx, gy)
    m = np.where(m > np.percentile(m, 80), m, 0)  # nur kräftige Details
    s = m.sum()
    if s <= 0:
        return 0.5, 0.5
    h, w = g.shape
    fy = float((m.sum(axis=1) * np.arange(h)).sum() / s / max(h - 1, 1))
    fx = float((m.sum(axis=0) * np.arange(w)).sum() / s / max(w - 1, 1))
    return min(max(fx, 0.15), 0.85), min(max(fy, 0.15), 0.85)


def _text_scan(path, times, is_photo):
    """Texterkennung (tesseract) auf mehreren Momenten und je drei Bildvarianten (grau, invertiert, kontrastreich).
    Liefert (hat_text, boxen) – Boxen normiert (x, y, w, h in 0..1), damit die Kamera den Text umgehen kann."""
    import os
    import tempfile
    found, boxes = False, []
    for t in times:
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "f.png")
            cmd = ["ffmpeg", "-v", "error", "-y"] + ([] if is_photo else ["-ss", f"{t:.2f}"]) + [
                "-i", path, "-frames:v", "1", "-vf", "scale=1280:-2", src]
            subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
            if not os.path.exists(src):
                continue
            pw, ph = 1280, None
            for k, vf in enumerate(["format=gray", "format=gray,negate", "format=gray,eq=contrast=2.2",
                                    # nur sehr helle Bildteile (weiße Story-Schrift auf unruhigem Grund)
                                    "format=gray,lutyuv=y='if(gt(val,205),0,255)'"]):
                png = os.path.join(tmp, f"v{k}.png")
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf", vf, png],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
                try:  # ein Kern je tesseract (mehrere laufen parallel); hängt eine Variante, die nächste prüfen
                    r = subprocess.run(["tesseract", png, "stdout", "--psm", "11", "-l", "deu+eng", "tsv"],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                                       timeout=120, env=dict(os.environ, OMP_THREAD_LIMIT="1"))
                except subprocess.TimeoutExpired:
                    continue
                words, long_word, here = 0, False, []
                for line in r.stdout.splitlines()[1:]:
                    parts = line.split("\t")
                    if len(parts) < 12:
                        continue
                    try:
                        conf = float(parts[10])
                        left, top, bw, bh = (int(parts[6]), int(parts[7]), int(parts[8]), int(parts[9]))
                    except ValueError:
                        continue
                    if parts[0] == "1" and ph is None:
                        ph = int(parts[9]) or None          # Seitenhöhe aus der ersten Zeile
                    word = parts[11].strip()
                    letters = sum(c.isalpha() for c in word)
                    if conf >= 60 and letters >= 3:
                        words += 1
                        long_word = long_word or letters >= 8
                        here.append((left, top, bw, bh))
                if words >= 2 or long_word:
                    found = True
                    hh = ph or 2276
                    boxes += [(l / pw, tp / hh, w / pw, h / hh) for l, tp, w, h in here]
    return found, boxes


def _has_text(path, times, is_photo):
    return _text_scan(path, times, is_photo)[0]


def free_region(boxes, pad=0.04, min_share=0.38):
    """Größter textfreier Bereich als volle Breite × Höhenband oder volle Höhe × Breitenband (normiert).
    None, wenn der freie Bereich zu klein ist."""
    if not boxes:
        return (0.0, 0.0, 1.0, 1.0)
    best = None
    for axis in ("y", "x"):
        spans = sorted((max(0, (b[1] if axis == "y" else b[0]) - pad),
                        min(1, (b[1] + b[3] if axis == "y" else b[0] + b[2]) + pad)) for b in boxes)
        free, cur = [], 0.0
        for a0, a1 in spans:
            if a0 > cur:
                free.append((cur, a0))
            cur = max(cur, a1)
        if cur < 1:
            free.append((cur, 1.0))
        for f0, f1 in free:
            size = f1 - f0
            if best is None or size > best[0]:
                best = (size, axis, f0, f1)
    if not best or best[0] < min_share:
        return None
    _, axis, f0, f1 = best
    return (0.0, f0, 1.0, f1 - f0) if axis == "y" else (f0, 0.0, f1 - f0, 1.0)


_FACE = None


def _looks_at_camera(path, t, w, h):
    """Schaut jemand frontal in die Kamera (Gesicht von vorn mit zwei Augen, ausreichend groß)?
    Typisch für den Anfang von Arbeitsvideos („Hallo, heute machen wir …“) – solche Stellen werden nicht geschnitten."""
    global _FACE
    try:
        import cv2
    except Exception:  # noqa: BLE001  (ohne OpenCV: keine Erkennung)
        return False
    if _FACE is None:
        _FACE = (cv2.CascadeClassifier(_cascade("haarcascade_frontalface_default.xml")),
                 cv2.CascadeClassifier(_cascade("haarcascade_eye_tree_eyeglasses.xml")))
    if _FACE[0].empty() or _FACE[1].empty():
        return False
    fw = 480
    fh = max(8, int(round(fw * h / max(w, 1))))
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-vf", f"scale={fw}:{fh}",
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout
    if len(raw) < fw * fh:
        return False
    g = np.frombuffer(raw[:fw * fh], dtype=np.uint8).reshape(fh, fw)
    faces = _FACE[0].detectMultiScale(g, scaleFactor=1.1, minNeighbors=6, minSize=(int(fw * 0.14), int(fw * 0.14)))
    for (x, y, fw_, fh_) in faces:
        eyes = _FACE[1].detectMultiScale(g[y:y + fh_ // 2 + fh_ // 8, x:x + fw_], scaleFactor=1.1, minNeighbors=5)
        if len(eyes) >= 2:
            return True
    return False


def skin_ratio(path, is_photo, dur=0.0):
    """Anteil hautfarbener Pixel (YCrCb) über einige Bilder – zeigt, ob ein Mensch/Kopf im Bild ist.
    Reine Studio-/Raumaufnahmen liegen deutlich darunter."""
    w, h = 160, 160
    times = [0.0] if is_photo else [max(0.0, dur * k / 4) for k in (1, 2, 3)]
    vals = []
    for t in times:
        cmd = ["ffmpeg", "-v", "error"] + ([] if is_photo else ["-ss", f"{t:.2f}"]) + ["-i", path, "-frames:v", "1",
               "-vf", f"scale={w}:{h}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        try:
            raw = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout
        except Exception:  # noqa: BLE001
            continue
        if len(raw) < w * h * 3:
            continue
        a = np.frombuffer(raw[:w * h * 3], dtype=np.uint8).reshape(h, w, 3).astype(np.int32)
        r, g, b = a[..., 0], a[..., 1], a[..., 2]
        y = (77 * r + 150 * g + 29 * b) >> 8
        cr = 128 + ((128 * r - 107 * g - 21 * b) >> 8)
        cb = 128 + ((-43 * r - 85 * g + 128 * b) >> 8)
        m = (cr >= 137) & (cr <= 173) & (cb >= 77) & (cb <= 125) & (y > 90)
        vals.append(float(m.mean()))
    return max(vals) if vals else 0.0


def analyze(path, is_photo):
    w, h, dur, transfer = _probe(path)
    info = {"kind": "photo" if is_photo else "video", "w": w, "h": h, "duration": dur,
            "hdr": transfer in ("smpte2084", "arib-std-b67"), "split": None, "split_at": 0.5,
            "focus": (0.5, 0.5), "moments": [0.0], "score": 0.0, "usable": False}
    if w <= 0 or h <= 0 or (not is_photo and dur <= 0.8):
        return info
    times = [0.0] if is_photo else [dur * k / 9 for k in range(1, 9)]
    frames = [(t, _frame(path, t, is_photo, w, h)) for t in times]
    frames = [(t, g) for t, g in frames if g is not None]
    if not frames:
        return info
    scored = []
    prev = None
    for t, g in frames:
        bright = float(g.mean())
        sharp = _sharp(g)
        motion = float(np.abs(g - prev).mean()) if prev is not None and prev.shape == g.shape else 0.0
        prev = g
        ok = 18 < bright < 240 and sharp > 15
        # gute Momente: scharf, nicht zu dunkel/hell, etwas Bewegung (aber kein Wackler)
        q = (min(sharp, 900) / 900) + 0.3 * min(motion, 12) / 12 - (0.6 if motion > 30 else 0) + (0 if ok else -2)
        if not is_photo:
            # Anfang meiden (Kamera wird ausgerichtet, Begrüßung); im ersten Drittel kein Blick in die Kamera
            if t < max(1.0, dur * 0.12):
                q -= 0.5
            if t < dur * 0.4 and ok and _looks_at_camera(path, t, w, h):
                q -= 3
                ok = False
        scored.append((q, t, g, ok))
    good = [s for s in scored if s[3]]
    if not good:
        return info
    good.sort(key=lambda s: -s[0])
    ref = good[0][2]
    info["borders"] = _borders(ref)
    t, b, l, r = info["borders"]
    if t + b > 0.6 or l + r > 0.6:
        return info                      # fast nur Rand: unbrauchbar
    inner = ref[int(t * ref.shape[0]): ref.shape[0] - int(b * ref.shape[0]), int(l * ref.shape[1]): ref.shape[1] - int(r * ref.shape[1])]
    if inner.size:
        ref = inner
    info["split"], info["split_at"] = _split(ref)
    info["focus"] = _focus(ref)
    info["score"] = float(np.mean([s[0] for s in good[:3]]))
    if not is_photo:
        picked = []
        for q, t, _g, _ok in good:  # verschiedene Momente, mindestens 1,2 s auseinander
            if all(abs(t - p) >= 1.2 for p in picked):
                start = max(0.0, min(t - 0.6, dur - 2.0))
                lead = [x for x in scored if not x[3] and x[1] < t and t - x[1] < 2.5 and x[0] < -1]
                picked.append(max(start, max((x[1] for x in lead), default=0.0) + 0.8) if lead else start)
        late = [p for p in picked if p >= max(0.8, dur * 0.1)]
        info["moments"] = late or picked or [0.0]   # Anfang nur, wenn es nichts anderes gibt
    try:
        info["text"], info["text_boxes"] = _text_scan(path, [0.0] if is_photo else sorted({min(0.4, dur / 4), min(1.2, dur / 3)} | {dur * k / 9 for k in range(1, 9)}), is_photo)
    except Exception:  # noqa: BLE001  (ohne tesseract: lieber vorsichtig sein)
        info["text"] = False
    info["usable"] = True
    return info


def _cascade(name):
    """Haar-Kaskade finden: aus dem opencv-Paket oder aus dem System (apt opencv-data)."""
    import glob
    cands = []
    try:
        import cv2
        cands.append(os.path.join(getattr(getattr(cv2, "data", None), "haarcascades", "") or "", name))
        cands.append(os.path.join(os.path.dirname(cv2.__file__), "data", name))
    except Exception:  # noqa: BLE001
        pass
    cands += glob.glob(f"/usr/share/opencv*/haarcascades/{name}") + glob.glob(f"/usr/share/opencv*/**/{name}", recursive=True)
    return next((c for c in cands if c and os.path.isfile(c)), cands[0] if cands else name)


def camera_check_ready():
    """Für das Protokoll: ist die Blick-in-die-Kamera-Erkennung verfügbar?"""
    try:
        import cv2
        ok = not cv2.CascadeClassifier(_cascade("haarcascade_frontalface_default.xml")).empty()
        if not ok:
            print("  Kamera-Erkennung: Kaskade nicht gefunden unter", _cascade("haarcascade_frontalface_default.xml"))
        return ok
    except Exception as e:  # noqa: BLE001
        print("  Kamera-Erkennung: opencv nicht nutzbar –", e)
        return False
