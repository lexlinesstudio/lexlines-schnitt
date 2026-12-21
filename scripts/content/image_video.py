#!/usr/bin/env python3
"""Image-Video Tattoo (Retargeting-Anzeige) aus der Mediathek.

MODUS=sichten   – neueste Tattoo-Dateien laden, Übersichtsbögen (Nummer, V = Video, Länge) nach out/ schreiben
MODUS=schneiden – Video aus ausgewählten Dateien schneiden (siehe beat_cut.py), Ergebnis nach out/

Läuft nur im Workflow image-video.yml. Nichts wird in der Mediathek verändert, nichts veröffentlicht.
Ergebnisse liegen nur als kurzlebiges Workflow-Artefakt vor (1 Tag).
"""
import json
import os
import subprocess
import sys
import tempfile
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import daily  # noqa: E402

FONT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts", "Montserrat-SemiBold.ttf")
OUT = "out"


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=width,height:format=duration", "-of", "json", path],
                       capture_output=True, text=True, timeout=60)
    try:
        d = json.loads(r.stdout)
        s = (d.get("streams") or [{}])[0]
        return float(d.get("format", {}).get("duration") or 0), int(s.get("width") or 0), int(s.get("height") or 0)
    except Exception:
        return 0.0, 0, 0


def tile(src, dst, label, at=None):
    pre = ["-ss", f"{at:.2f}"] if at is not None else []
    subprocess.run(["ffmpeg", "-y", "-v", "error", *pre, "-i", src, "-frames:v", "1", "-vf",
                    "scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2:color=0x222222,"
                    "drawbox=x=0:y=0:w=270:h=38:color=black@0.8:t=fill,"
                    f"drawtext=fontfile='{FONT}':text='{label}':fontsize=24:fontcolor=white:x=8:y=7",
                    "-q:v", "4", dst], timeout=120)
    return os.path.exists(dst)


def sheet(tiles, name):
    per, cols = 24, 8
    n_sheet = 0
    for n in range(0, len(tiles), per):
        group = tiles[n:n + per]
        while len(group) % cols:
            group.append(group[-1])
        args = []
        for t in group:
            args += ["-i", t]
        layout = "|".join(f"{(k % cols) * 270}_{(k // cols) * 480}" for k in range(len(group)))
        n_sheet += 1
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args, "-filter_complex",
                        f"xstack=inputs={len(group)}:layout={layout}", "-q:v", "4",
                        os.path.join(OUT, f"{name}_{n_sheet:02d}.jpg")], timeout=300)


def sichten():
    os.makedirs(OUT, exist_ok=True)
    area = os.environ.get("BEREICH", "tattoo")
    url = f"{daily.API}?{urllib.parse.urlencode({'list': 1, 'area': area})}"
    items = [m for m in json.loads(daily.api_request(url))["items"] if int(m.get("used") or 0) < 9999]
    for m in items:
        m["id"] = int(m["id"])
    items.sort(key=lambda m: -m["id"])
    vids = [m for m in items if str(m.get("mime", "")).startswith("video/")][:int(os.environ.get("N_VIDEO", "48"))]
    imgs = [m for m in items if str(m.get("mime", "")).startswith("image/")][:int(os.environ.get("N_BILD", "48"))]
    print(f"{area}: {len(items)} Dateien, gesichtet {len(vids)} Videos und {len(imgs)} Bilder (neueste zuerst)")
    meta = []
    with tempfile.TemporaryDirectory() as tmp:
        vt, it = [], []
        for m in vids:
            src = os.path.join(tmp, f"m{m['id']}.mp4")
            try:
                daily.download(m["id"], src)
            except Exception as e:
                print("Laden fehlgeschlagen", m["id"], e)
                continue
            dur, w, h = probe(src)
            meta.append({"id": m["id"], "typ": "video", "dauer": round(dur, 1), "w": w, "h": h})
            for k, f in enumerate((0.2, 0.5, 0.8)):
                t = os.path.join(tmp, f"v{m['id']}_{k}.jpg")
                if tile(src, t, f"{m['id']} V {dur:.0f}s {int(f * 100)}%", at=max(0.0, dur * f)):
                    vt.append(t)
            os.remove(src)
        for m in imgs:
            src = os.path.join(tmp, f"m{m['id']}.jpg")
            try:
                daily.download(m["id"], src)
            except Exception as e:
                print("Laden fehlgeschlagen", m["id"], e)
                continue
            _, w, h = probe(src)
            meta.append({"id": m["id"], "typ": "bild", "w": w, "h": h})
            t = os.path.join(tmp, f"b{m['id']}.jpg")
            if tile(src, t, f"{m['id']} B"):
                it.append(t)
            os.remove(src)
        sheet(vt, "videos")
        sheet(it, "bilder")
    with open(os.path.join(OUT, "liste.json"), "w") as f:
        json.dump(meta, f)
    print("fertig:", sorted(os.listdir(OUT)))


if __name__ == "__main__":
    modus = os.environ.get("MODUS", "sichten")
    if modus == "sichten":
        sichten()
    else:
        import beat_cut
        beat_cut.main()
