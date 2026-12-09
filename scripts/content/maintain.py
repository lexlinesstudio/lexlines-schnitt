#!/usr/bin/env python3
"""Mediathek-Pflege (läuft im GitHub-Workflow „Mediathek pflegen“).

Modus über Umgebungsvariable AKTION:
  pruefen      – fehlende Vorschaubilder für Videos erzeugen und hochladen,
                 Doppelte über Bild-Fingerabdruck finden (nur Bericht, nichts löschen),
                 Übersichtsbögen mit Nummern nach ./boegen/ schreiben (zur Sichtprüfung der Kategorien)
  verschieben  – ANGABE z. B. "haar:12,15,18;pmu:40,41" → Kategorie ändern
  loeschen     – ANGABE z. B. "12,15,18" → diese Dateien endgültig löschen (nur nach ausdrücklichem Ja)
"""
import json
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import daily  # noqa: E402  (api_request, multipart, API)

AKTION = os.environ.get("AKTION", "pruefen")
ANGABE = os.environ.get("ANGABE", "")
FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "Lato-Light.ttf")


def post_form(query, fields):
    import urllib.parse
    body = urllib.parse.urlencode(fields).encode()
    return json.loads(daily.api_request(f"{daily.API}?{query}", data=body,
                                        headers={"Content-Type": "application/x-www-form-urlencoded"}))


def frame_gray(path, t, size=(9, 8)):
    cmd = ["ffmpeg", "-v", "error"] + (["-ss", f"{t:.2f}"] if t is not None else []) + [
        "-i", path, "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}:flags=area", "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    raw = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60).stdout
    if len(raw) < size[0] * size[1]:
        return None
    return np.frombuffer(raw[:size[0] * size[1]], dtype=np.uint8).reshape(size[1], size[0]).astype(np.int16)


def dhash(g):
    return (g[:, 1:] > g[:, :-1]).flatten()


def aspect(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", path], stdout=subprocess.PIPE, universal_newlines=True, timeout=30).stdout.strip()
    try:
        w, h = [int(x) for x in out.split(",")[:2]]
        return w / h if h else 0
    except ValueError:
        return 0


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         stdout=subprocess.PIPE, universal_newlines=True, timeout=30).stdout.strip()
    try:
        return float(out)
    except ValueError:
        return 0.0


def make_thumb(path, dst, is_video):
    cmd = ["ffmpeg", "-y", "-v", "error"] + (["-ss", "0.8"] if is_video else []) + [
        "-i", path, "-frames:v", "1", "-vf", "scale=480:480:force_original_aspect_ratio=decrease", "-q:v", "4", dst]
    subprocess.run(cmd, timeout=60)
    if not os.path.exists(dst) and is_video:  # sehr kurze Videos: erstes Bild
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", path, "-frames:v", "1", "-vf",
                        "scale=480:480:force_original_aspect_ratio=decrease", "-q:v", "4", dst], timeout=60)
    return os.path.exists(dst)


def upload_thumb(mid, path):
    body, boundary = daily.multipart({"id": str(mid)}, path, "t", "t.jpg")
    daily.api_request(f"{daily.API}?thumb=1", data=body, headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})


def sheets(items, thumbs, outdir):
    """Übersichtsbögen: 6 × 6 Kacheln mit Nummer und aktueller Kategorie."""
    os.makedirs(outdir, exist_ok=True)
    lab = {"tattoo": "T", "haar": "H", "pmu": "P", "eingang": "N", "aussortiert": "X"}
    tiles = []
    for m in items:
        src = thumbs.get(m["id"])
        if not src:
            continue
        t = os.path.join(os.path.dirname(src), f"tile_{m['id']}.jpg")
        label = f"{m['id']} {lab.get(m['area'], '?')}{' V' if m['kind'] == 'video' else ''}"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf",
                        "scale=300:300:force_original_aspect_ratio=decrease,pad=300:300:(ow-iw)/2:(oh-ih)/2:color=0x222222,"
                        f"drawbox=x=0:y=0:w=300:h=40:color=black@0.75:t=fill,"
                        f"drawtext=fontfile='{FONT}':text='{label}':fontsize=28:fontcolor=white:x=8:y=6",
                        "-q:v", "5", t], timeout=60)
        if os.path.exists(t):
            tiles.append(t)
    per = 36
    for n in range(0, len(tiles), per):
        group = tiles[n:n + per]
        while len(group) % 6:
            group.append(group[-1])
        args = []
        for t in group:
            args += ["-i", t]
        rows = len(group) // 6
        layout = "|".join(f"{(k % 6) * 300}_{(k // 6) * 300}" for k in range(len(group)))
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex",
                        f"xstack=inputs={len(group)}:layout={layout}:fill=black", "-q:v", "4",
                        os.path.join(outdir, f"bogen_{n // per + 1:02d}.jpg")], timeout=120)
        print(f"Bogen {n // per + 1}: {rows} Reihen")


def pruefen():
    items = json.loads(daily.api_request(f"{daily.API}?list=1&area=all"))["items"]
    for m in items:  # MySQL liefert Zahlen als Text
        m["id"], m["size"], m["has_thumb"] = int(m["id"]), int(m.get("size") or 0), int(m.get("has_thumb") or 0)
    print(f"Mediathek: {len(items)} Dateien")
    prints, thumbs = {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        for k, m in enumerate(sorted(items, key=lambda x: int(x["id"]))):
            is_video = str(m["mime"]).startswith("video/")
            path = os.path.join(tmp, f"m{m['id']}" + (".mp4" if is_video else ".img"))
            try:
                with open(path, "wb") as f:
                    f.write(daily.api_request(f"{daily.API}?get={m['id']}"))
            except Exception as e:  # noqa: BLE001
                print(f"  {m['id']}: Download fehlgeschlagen ({e})")
                continue
            time.sleep(0.3)
            th = os.path.join(tmp, f"t{m['id']}.jpg")
            if make_thumb(path, th, is_video):
                thumbs[m["id"]] = th
                if is_video and not int(m.get("has_thumb") or 0):
                    try:
                        upload_thumb(m["id"], th)
                    except Exception as e:  # noqa: BLE001
                        print(f"  {m['id']}: Vorschau nicht hochgeladen ({e})")
            # Fingerabdruck
            ar = aspect(path)
            if is_video:
                d = duration(path)
                fr = [frame_gray(path, d * p) for p in (0.1, 0.3, 0.5, 0.7, 0.9)] if d > 0 else []
                fr = [dhash(g) for g in fr if g is not None]
                prints[m["id"]] = ("v", round(d, 1), fr, int(m.get("size") or 0), ar)
            else:
                g = frame_gray(path, None)
                prints[m["id"]] = ("i", 0, [dhash(g)] if g is not None else [], int(m.get("size") or 0), ar)
            os.remove(path)
            if k % 25 == 0:
                print(f"  … {k + 1}/{len(items)}")
        # Doppelte gruppieren
        ids = sorted(prints)
        seen, groups = set(), []
        for i, a in enumerate(ids):
            if a in seen or not prints[a][2]:
                continue
            grp = [a]
            for b in ids[i + 1:]:
                if b in seen or not prints[b][2] or prints[a][0] != prints[b][0]:
                    continue
                pa, pb = prints[a], prints[b]
                if pa[0] == "v" and abs(pa[1] - pb[1]) > 0.4:      # Videos: gleiche Laufzeit
                    continue
                if pa[4] and pb[4] and abs(pa[4] - pb[4]) / max(pa[4], pb[4]) > 0.06:   # gleiches Format
                    continue
                dist = np.mean([np.count_nonzero(x != y) for x, y in zip(pa[2], pb[2])]) if len(pa[2]) == len(pb[2]) else 99
                if dist <= (6 if pa[0] == "v" else 4):
                    grp.append(b)
                    seen.add(b)
            if len(grp) > 1:
                groups.append(grp)
        drop = []
        for grp in groups:
            keep = max(grp, key=lambda x: (prints[x][3], -x))   # größte Datei (beste Qualität) bleibt
            drop += [x for x in grp if x != keep]
            print(f"Doppelt: behalten {keep}, doppelt {[x for x in grp if x != keep]}")
        print(f"DOPPELTE_GESAMT={len(drop)}")
        print("DOPPELTE_IDS=" + ",".join(map(str, sorted(drop))))
        if AKTION == "doppelte_loeschen":
            done = 0
            for k in range(0, len(drop), 40):
                res = post_form("delete=1", {"ids": ",".join(map(str, drop[k:k + 40]))})
                done += int(res.get("deleted") or 0)
            print(f"GELOESCHT={done}")
            return
        keep_items = [m for m in items if m["id"] not in set(drop)]
        sheets(sorted(keep_items, key=lambda x: int(x["id"])), thumbs, "boegen")
        with open(os.path.join("boegen", "liste.json"), "w") as f:
            json.dump({"items": items, "doppelt": drop}, f)


CACHE = os.environ.get("MDCACHE", ".mdcache")


def _check_one(m, tmp, need_analysis):
    """Eine Datei laden: Vorschaubild (falls fehlt), Fingerabdruck, ggf. Text-/Collagen-Prüfung."""
    import analyze
    is_video = str(m["mime"]).startswith("video/")
    path = os.path.join(tmp, f"m{m['id']}" + (".mp4" if is_video else ".img"))
    out = {"id": m["id"], "ok": False}
    try:
        with open(path, "wb") as f:
            f.write(daily.api_request(f"{daily.API}?get={m['id']}"))
        th = os.path.join(tmp, f"t{m['id']}.jpg")
        if not m["has_thumb"] and make_thumb(path, th, is_video):
            try:
                upload_thumb(m["id"], th)
                out["thumb"] = True
            except Exception as e:  # noqa: BLE001
                print(f"  {m['id']}: Vorschau nicht hochgeladen ({e})")
        if os.path.exists(th):
            os.remove(th)
        ar = aspect(path)
        if is_video:
            d = duration(path)
            fr = [frame_gray(path, d * p) for p in (0.1, 0.3, 0.5, 0.7, 0.9)] if d > 0 else []
            out["print"] = ["v", round(d, 1), [dhash(g).tolist() for g in fr if g is not None], m["size"], ar]
        else:
            g = frame_gray(path, None)
            out["print"] = ["i", 0, [dhash(g).tolist()] if g is not None else [], m["size"], ar]
        if need_analysis:
            w, h, dur, _t = analyze._probe(path)
            if w and h:
                if is_video:
                    g = analyze._frame(path, dur * 0.5, False, w, h)
                    times = sorted({min(0.4, dur / 4), dur * 0.35, dur * 0.7}) if dur > 0 else [0.0]
                else:
                    g = analyze._frame(path, 0, True, w, h)
                    times = [0.0]
                split = analyze._split(g)[0] if g is not None else None
                try:
                    found, boxes = analyze._text_scan(path, times, not is_video)
                    # nur „viel Text“ aussortieren: kein großer textfreier Bereich mehr übrig
                    text = found and analyze.free_region(boxes) is None
                except Exception:  # noqa: BLE001
                    text = False
                out["text"], out["split"] = bool(text), split
        out["ok"] = True
    except Exception as e:  # noqa: BLE001
        print(f"  {m['id']}: übersprungen ({e})")
    finally:
        if os.path.exists(path):
            os.remove(path)
    return out


def _dupes(prints, size):
    ids = sorted(prints)
    seen, drop = set(), []
    for i, a in enumerate(ids):
        pa = prints[a]
        if a in seen or not pa[2]:
            continue
        grp = [a]
        for b in ids[i + 1:]:
            pb = prints[b]
            if b in seen or not pb[2] or pa[0] != pb[0] or len(pa[2]) != len(pb[2]):
                continue
            if pa[0] == "v" and abs(pa[1] - pb[1]) > 0.4:
                continue
            if pa[4] and pb[4] and abs(pa[4] - pb[4]) / max(pa[4], pb[4]) > 0.06:
                continue
            dist = np.mean([np.count_nonzero(np.array(x) != np.array(y)) for x, y in zip(pa[2], pb[2])])
            if dist <= (6 if pa[0] == "v" else 4):
                grp.append(b)
                seen.add(b)
        if len(grp) > 1:
            keep = max(grp, key=lambda x: (size.get(x, 0), -x))
            drop += [x for x in grp if x != keep]
    return drop


def nacht():
    """Nachtpflege: Vorschaubilder ergänzen; Doppelte, Text und Collagen nach „Aussortiert“ (nichts wird gelöscht);
    früher gesperrte Dateien ebenfalls dorthin; alles als geprüft markieren; Bögen für „Neu / unsortiert“."""
    from concurrent.futures import ThreadPoolExecutor
    t0 = time.time()
    limit = float(os.environ.get("ZEIT_MIN", "300")) * 60
    os.makedirs(CACHE, exist_ok=True)
    cfile = os.path.join(CACHE, "prints.json")
    cache = json.load(open(cfile)) if os.path.exists(cfile) else {}
    data = json.loads(daily.api_request(f"{daily.API}?list=1&area=all"))
    items = data["items"]
    # Vorher/Nachher-Paare nie aussortieren (sehen sich ähnlich, sind aber gewollt zwei Bilder)
    keep_ba = {int(x) for p in data.get("pairs") or [] for x in (p["vorher"], p["nachher"])}
    for m in items:
        for k in ("id", "size", "has_thumb", "used", "checked"):
            m[k] = int(m.get(k) or 0)
    ids_now = {str(m["id"]) for m in items}
    cache = {k: v for k, v in cache.items() if k in ids_now}
    print(f"Mediathek: {len(items)} Dateien · Fingerabdrücke im Speicher: {len(cache)}")
    todo = [m for m in sorted(items, key=lambda x: x["id"])
            if str(m["id"]) not in cache or not m["checked"] or not m["has_thumb"]]
    print(f"Zu prüfen: {len(todo)}")
    moved, checked_ids, thumbs = 0, [], 0
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(max_workers=4) as pool:
        for n in range(0, len(todo), 40):
            if time.time() - t0 > limit:
                print("Zeitlimit – Rest folgt im nächsten Lauf")
                break
            chunk = todo[n:n + 40]
            flagged = []
            for m, res in zip(chunk, pool.map(lambda x: _check_one(x, tmp, not x["checked"] and x["area"] != "aussortiert"), chunk)):
                if not res["ok"]:
                    continue
                cache[str(m["id"])] = res["print"]
                thumbs += 1 if res.get("thumb") else 0
                if (res.get("text") or res.get("split")) and m["id"] not in keep_ba:
                    flagged.append((m["id"], "Text" if res.get("text") else "Collage"))
                checked_ids.append(m["id"])
            if flagged:
                post_form("move=1", {"area": "aussortiert", "ids": ",".join(str(i) for i, _ in flagged)})
                moved += len(flagged)
                print(f"  → Aussortiert: {', '.join(f'{i} ({w})' for i, w in flagged)}")
            json.dump(cache, open(cfile, "w"))
            for k in range(0, len(checked_ids), 80):
                post_form("checked=1", {"ids": ",".join(map(str, checked_ids[k:k + 80]))})
            checked_ids.clear()
            print(f"  … {min(n + 40, len(todo))}/{len(todo)} · {int((time.time() - t0) / 60)} Min")
    drop = _dupes({int(k): v for k, v in cache.items()}, {m["id"]: m["size"] for m in items})
    drop = [d for d in drop if d not in keep_ba and next((m for m in items if m["id"] == d), {}).get("area") != "aussortiert"]
    for k in range(0, len(drop), 60):
        post_form("move=1", {"area": "aussortiert", "ids": ",".join(map(str, drop[k:k + 60]))})
    locked = [m["id"] for m in items if m["used"] >= 9999 and m["area"] != "aussortiert" and m["id"] not in set(drop)]
    if locked:
        post_form("move=1", {"area": "aussortiert", "ids": ",".join(map(str, locked))})
    print(f"ERGEBNIS: Text/Collage {moved} · Doppelte {len(drop)} · früher gesperrt {len(locked)} → Aussortiert · Vorschaubilder ergänzt {thumbs}")
    if drop:
        print("DOPPELT_IDS=" + ",".join(map(str, drop)))
    items = json.loads(daily.api_request(f"{daily.API}?list=1&area=all"))["items"]
    for m in items:
        m["id"] = int(m["id"])
    counts = {}
    for m in items:
        counts[m["area"]] = counts.get(m["area"], 0) + 1
    print("STAND: " + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    inbox = [m for m in items if m["area"] == "eingang"]
    os.makedirs("boegen", exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        th = {}
        for m in inbox:
            path = os.path.join(tmp, f"m{m['id']}")
            try:
                with open(path, "wb") as f:
                    f.write(daily.api_request(f"{daily.API}?get={m['id']}"))
                t = os.path.join(tmp, f"t{m['id']}.jpg")
                if make_thumb(path, t, str(m["mime"]).startswith("video/")):
                    th[m["id"]] = t
            except Exception:  # noqa: BLE001
                pass
            if os.path.exists(path):
                os.remove(path)
        sheets(inbox, th, "boegen")
    with open(os.path.join("boegen", "liste.json"), "w") as f:
        json.dump({"eingang": [m["id"] for m in inbox], "stand": counts}, f)


def nachpruefen():
    """Wegen Text Aussortiertes erneut prüfen: nur Dateien mit viel Text bleiben in „Aussortiert“,
    der Rest kommt nach „Neu / unsortiert“ (und wird dann einsortiert). Danach Bögen von „Neu / unsortiert“.
    Robust: Ergebnisse in Fertig-Reihenfolge, Rückgabe in kleinen Paketen, Zeitlimit, Fortschritt im Log,
    bereits als „viel Text“ bestätigte Dateien werden beim nächsten Lauf übersprungen."""
    from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FTimeout
    import analyze
    t0 = time.time()
    limit = float(os.environ.get("ZEIT_MIN", "300")) * 60
    os.makedirs(CACHE, exist_ok=True)
    hfile = os.path.join(CACHE, "nachpruefen_text.json")
    heavy_known = set(json.load(open(hfile))) if os.path.exists(hfile) else set()
    ids = [int(x) for x in ANGABE.replace(" ", "").split(",") if x.strip().isdigit()]
    data = json.loads(daily.api_request(f"{daily.API}?list=1&area=all"))
    items = {int(m["id"]): m for m in data["items"]}
    ids = [i for i in ids if i in items and items[i]["area"] == "aussortiert" and int(items[i].get("used") or 0) < 9999]
    skip = [i for i in ids if i in heavy_known]
    ids = [i for i in ids if i not in heavy_known]
    print(f"Nachprüfen: {len(ids)} Dateien (schon bestätigt viel Text, übersprungen: {len(skip)})", flush=True)

    def check(mid):
        m = items[mid]
        is_video = str(m["mime"]).startswith("video/")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "f" + (".mp4" if is_video else ".img"))
            try:
                with open(path, "wb") as f:
                    f.write(daily.api_request(f"{daily.API}?get={mid}"))
                w, h, dur, _t = analyze._probe(path)
                times = sorted({min(0.4, dur / 4), dur * 0.35, dur * 0.7}) if is_video and dur > 0 else [0.0]
                found, boxes = analyze._text_scan(path, times, not is_video)
                return mid, bool(found and analyze.free_region(boxes) is None)
            except Exception as e:  # noqa: BLE001
                print(f"  {mid}: übersprungen ({e})", flush=True)
                return mid, None

    back, stay, err, moved, done = [], 0, 0, 0, 0

    def flush_back():
        nonlocal moved
        if back:
            post_form("move=1", {"area": "eingang", "ids": ",".join(map(str, back))})
            print(f"  → Neu / unsortiert: {','.join(map(str, back))}", flush=True)
            moved += len(back)
            back.clear()

    pool = ThreadPoolExecutor(max_workers=4)
    futs = [pool.submit(check, mid) for mid in ids]
    try:
        for fut in as_completed(futs, timeout=max(60, limit - (time.time() - t0))):
            mid, heavy = fut.result()
            done += 1
            if heavy is None:
                err += 1
            elif heavy:
                stay += 1
                heavy_known.add(mid)
            else:
                back.append(mid)
            if len(back) >= 10:
                flush_back()
            if done % 25 == 0:
                json.dump(sorted(heavy_known), open(hfile, "w"))
                print(f"  … {done}/{len(ids)} · {int((time.time() - t0) / 60)} Min · zurück {moved + len(back)} · bleibt {stay}", flush=True)
    except FTimeout:
        print(f"Zeitlimit erreicht – Rest macht der nächste Lauf ({len(ids) - done} offen)", flush=True)
    for f in futs:
        f.cancel()
    pool.shutdown(wait=False, cancel_futures=True)
    flush_back()
    json.dump(sorted(heavy_known), open(hfile, "w"))
    print(f"ERGEBNIS: bleibt aussortiert (viel Text) {stay + len(skip)} · zurück nach Neu/unsortiert {moved} · nicht prüfbar {err} · offen {len(ids) - done}", flush=True)
    if done == len(ids):
        boegen_eingang()


def boegen_eingang():
    items = json.loads(daily.api_request(f"{daily.API}?list=1&area=all"))["items"]
    for m in items:
        m["id"] = int(m["id"])
    counts = {}
    for m in items:
        counts[m["area"]] = counts.get(m["area"], 0) + 1
    print("STAND: " + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    inbox = sorted([m for m in items if m["area"] == "eingang"], key=lambda m: m["id"])
    os.makedirs("boegen", exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        th = {}
        for m in inbox:
            t = os.path.join(tmp, f"t{m['id']}.jpg")
            path = os.path.join(tmp, f"m{m['id']}")
            try:
                with open(path, "wb") as f:
                    f.write(daily.api_request(f"{daily.API}?get={m['id']}"))
                if make_thumb(path, t, str(m["mime"]).startswith("video/")):
                    th[m["id"]] = t
            except Exception:  # noqa: BLE001
                pass
            if os.path.exists(path):
                os.remove(path)
        sheets(inbox, th, "boegen")
    with open(os.path.join("boegen", "liste.json"), "w") as f:
        json.dump({"eingang": [m["id"] for m in inbox], "stand": counts}, f)


def verschieben():
    for part in filter(None, ANGABE.replace(" ", "").split(";")):
        area, ids = part.split(":", 1)
        res = post_form("move=1", {"area": area, "ids": ids})
        print(f"{area}: {res.get('moved')} verschoben")


def sperren():
    ids = ANGABE.replace(" ", "")
    if ids:
        res = post_form("exclude=1", {"ids": ids})
        print(f"gesperrt: {res.get('excluded')}")


def loeschen():
    ids = ANGABE.replace(" ", "")
    if ids:
        res = post_form("delete=1", {"ids": ids})
        print(f"gelöscht: {res.get('deleted')}")


if __name__ == "__main__":
    {"pruefen": pruefen, "doppelte_loeschen": pruefen, "nacht": nacht, "nachpruefen": nachpruefen, "boegen": boegen_eingang, "verschieben": verschieben, "sperren": sperren, "loeschen": loeschen}[AKTION]()
