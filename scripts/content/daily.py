#!/usr/bin/env python3
"""Täglicher Schnitt: holt Material je Kategorie aus der Mediathek, baut einen Reel und eine Story und legt beides in „Content heute“ ab.

Läuft im GitHub-Workflow (.github/workflows/content.yml). Anmeldung am Server per GitHub-OIDC (kein Passwort nötig).
Kategorien: Tattoo, Haarpigmentierung, Permanent Make-up (Augenbrauen + Lippen).
"""
import datetime
import json
import os
import random
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
API = os.environ.get("CONTENT_API", "https://app.lexlines.de/api/content.php")
TOKEN = os.environ.get("CONTENT_TOKEN", "")
_OIDC = {"t": "", "at": 0.0}


def auth_headers():
    """Ohne gespeichertes Passwort: GitHub stellt pro Lauf ein signiertes Kurzzeit-Ticket aus (OIDC), der Server prüft es."""
    import time
    if TOKEN:
        return {"X-Token": TOKEN}
    if not _OIDC["t"] or time.time() - _OIDC["at"] > 240:
        req = urllib.request.Request(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=lexlines-content",
                                     headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
        with urllib.request.urlopen(req, timeout=30) as r:
            _OIDC["t"], _OIDC["at"] = json.loads(r.read())["value"], time.time()
    return {"X-GitHub-OIDC": _OIDC["t"]}
PER_RUN = 5
SHOW_N = 8   # Szenen je Foto-Show (Fotos, jede dritte ein Video)
GRID_N = 4   # Videos je Raster-Reel  # Dateien pro Kategorie und Tag

CATEGORIES = {
    "tattoo": ("Tattoo", "tattoo", ["PROZESS", "DETAIL", "HANDWERK", "MOTIV"]),
    "haar": ("Haarpigmentierung", "haar", ["PROZESS", "ERGEBNIS", "DICHTE", "NATÜRLICH"]),
    "pmu": ("Permanent Make-up", "pmu", ["PROZESS", "DETAIL", "PRÄZISION", "ERGEBNIS"]),
}


def api_request(url, data=None, headers=None, tries=8):
    """Mit Wiederholung: Hoster antwortet gelegentlich verzögert."""
    import time
    for n in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={**auth_headers(), "User-Agent": "LexLines-Content/1.0", **(headers or {})})
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code < 500:
                raise
            if n == tries - 1:
                raise
            print(f"Server antwortet nicht ({e}), neuer Versuch in {15 * (n + 1)} s")
            time.sleep(15 * (n + 1))


PAIRS = {}
SERIES = {}


def list_media(areas):
    url = f"{API}?{urllib.parse.urlencode({'list': 1, 'area': areas})}"
    data = json.loads(api_request(url))
    PAIRS[areas] = [p for p in data.get("pairs") or [] if int(p.get("used") or 0) < 9999]
    SERIES[areas] = data.get("series") or []
    # gesperrte Dateien nie schneiden; Vorher/Nachher- und Buchstaben-Gruppen (IMG_1234a/b) nie einzeln –
    # die kommen nur gemeinsam im Vorher/Nachher-Reel (ba_content)
    items = [m for m in data["items"] if int(m.get("used") or 0) < 9999]
    alone = [m for m in items if not int(m.get("paired") or 0)]
    print(f"{areas}: {len(items) - len(alone)} Dateien gehören zu Vorher/Nachher-Paaren – nur gemeinsam verwendet")
    return alone


def ba_content(key, label, areas, today, rng):
    """Vorher/Nachher (Dateinamen „vorher 1“/„nachher 1“): je Tag ein Paar als Reel, Story und Feed-Bild.
    Gleiche Person, gleiche Bildbehandlung für beide Seiten – nichts wird am Ergebnis verändert."""
    pairs = PAIRS.get(areas) or []
    if not pairs:
        return False
    low = min(int(p["used"]) for p in pairs)
    p = rng.choice([x for x in pairs if int(x["used"]) == low])
    with tempfile.TemporaryDirectory() as tmp:
        src = []
        for mid, mime in ((p["vorher"], p["mime_v"]), (p["nachher"], p["mime_n"])):
            dst = os.path.join(tmp, f"m{mid}" + (".mp4" if str(mime).startswith("video/") else ".jpg"))
            download(mid, dst)
            src.append(dst)
        ids = [p["vorher"], p["nachher"]]
        mk = [sys.executable, os.path.join(HERE, "make_reel.py"), "--ba", "--category", key, "--counter", "0"]
        made = False
        for kind, extra, ext in (("reel", [], "mp4"), ("story", ["--story"], "mp4"), ("bild", ["--still"], "jpg")):
            out = os.path.join(tmp, f"{key}_vorher_nachher_{kind}_{today}.{ext}")
            try:
                run(mk + extra + ["--out", out, *src])
            except subprocess.CalledProcessError:
                print(f"{label}: Vorher/Nachher-{kind} nicht möglich")
                continue
            ingest(out, areas.split(",")[0], kind, today, ids if kind == "reel" else [],
                   caption=f"Vorher / Nachher – {label}")
            made = True
        if made:
            print(f"{label}: Vorher/Nachher-Paar {p['n']} (IDs {p['vorher']}/{p['nachher']}) verarbeitet")
        return made


def download(media_id, dst):
    import time
    time.sleep(1.5)  # schonend für den Hoster
    with open(dst, "wb") as f:
        f.write(api_request(f"{API}?get={media_id}"))


def multipart(fields, file_path, file_field, file_name, extra=None):
    """extra: weitere Dateien als {Feldname: Pfad} (z. B. das Vorschaubild)."""
    boundary = uuid.uuid4().hex
    body = bytearray()
    for k, v in fields.items():
        body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    for field, path, name in [(file_field, file_path, file_name)] + [(k, v, os.path.basename(v)) for k, v in (extra or {}).items()]:
        with open(path, "rb") as f:
            data = f.read()
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{name}\"\r\n"
                 f"Content-Type: application/octet-stream\r\n\r\n").encode()
        body += data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return bytes(body), boundary


def poster(video_path, at=1.2):
    """Standbild aus dem Video als Vorschau (das iPhone zeigt Videos ohne Vorschaubild nur schwarz)."""
    out = video_path.rsplit(".", 1)[0] + "_t.jpg"
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(at), "-i", video_path, "-frames:v", "1",
                        "-vf", "scale=-2:960", "-q:v", "4", out], check=True, timeout=60)
        return out if os.path.getsize(out) > 1000 else None
    except Exception as e:
        print("Vorschaubild fehlgeschlagen:", e)
        return None


PREVIEW = os.environ.get("PREVIEW") == "1"
# Täglicher Vorrat je Kategorie (Reels; je Reel bis zu 2 Stories; dazu 1 Feed-Bild). Manuell überschreibbar mit ANZAHL.
# Bereiche, für die automatisch NICHTS erstellt wird (Reels, Stories, Bilder, Blog-Reels).
# Alex 20.12.2026: nur noch Tattoo und Permanent Make-up. Wieder aktivieren: Eintrag entfernen.
PAUSIERT = {"haar"}

QUOTA = {"tattoo": 2, "haar": 1, "pmu": 1}
_ANZ = os.environ.get("ANZAHL") or ""
BLOG_JSON = "https://lexlines.de/blog-share.json"
TOPIC_AREA = {"tattoo": "tattoo", "hair": "haar", "haar": "haar", "pmu": "pmu"}


def ingest(file_path, area, kind, day, media_ids, caption="", ref="", poster_at=1.2):
    import shutil
    os.makedirs("vorschau", exist_ok=True)       # Kopie für die Standbild-Kontrolle
    shutil.copy(file_path, os.path.join("vorschau", os.path.basename(file_path)))
    if PREVIEW:
        print("vorschau:", os.path.basename(file_path))
        return
    name = os.path.basename(file_path)
    body, boundary = multipart({"area": area, "kind": kind, "day": day, "media_ids": ",".join(map(str, media_ids)),
                                "caption": caption, "ref": ref},
                               file_path, "c", name,
                               extra={"t": t} if file_path.endswith(".mp4") and (t := poster(file_path, poster_at)) else None)
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    res = json.loads(api_request(f"{API}?ingest=1", data=body, headers=headers))
    print("abgelegt:", kind, area, res.get("id"))
    return res


def run(cmd):
    subprocess.run(cmd, check=True)


def run_reel(cmd):
    """make_reel starten, Ausgabe durchreichen und die IDs der wirklich verwendeten Dateien zurückgeben."""
    res = subprocess.run(cmd, capture_output=True, text=True)
    sys.stdout.write(res.stdout)
    sys.stderr.write(res.stderr)
    if res.returncode != 0:
        raise subprocess.CalledProcessError(res.returncode, cmd)
    ids = []
    for ln in res.stdout.splitlines():
        if ln.startswith("verwendet:"):
            for name in ln.split(":", 1)[1].split(","):
                name = name.strip()
                if name.startswith("m") and name[1:].split(".")[0].isdigit():
                    ids.append(int(name[1:].split(".")[0]))
    return ids


REST_DAYS = (28, 14, 7)   # so lange bleibt ein gezeigtes Bild gesperrt (kürzer nur, wenn sonst zu wenig Material da ist)


def rested(items, need, today):
    """Nur Material, das länger nicht gezeigt wurde. Reicht es nicht, wird die Sperre schrittweise verkürzt."""
    t = datetime.date.fromisoformat(today)
    for days in REST_DAYS:
        cut = (t - datetime.timedelta(days=days)).isoformat()
        pool = [m for m in items if not m.get("last_used") or str(m["last_used"])[:10] < cut]
        if len(pool) >= need:
            return pool, days
    return items, 0


def pick(items, n, rng):
    """Zuerst nie verwendete Dateien, dann die am seltensten verwendeten – innerhalb einer Stufe zufällig."""
    by_use = {}
    for m in items:
        by_use.setdefault(int(m.get("used") or 0), []).append(m)
    out = []
    for used in sorted(by_use):
        group = by_use[used][:]
        rng.shuffle(group)
        out += group
        if len(out) >= n:
            break
    return out[:n]


def feed_image(key, label, areas, items, today, rng):
    """Ein Feed-Bild (4:5) je Kategorie und Tag: bestes textfreies Foto, am seltensten verwendet."""
    imgs, _d = rested([m for m in items if str(m["mime"]).startswith("image")], 6, today)
    photos = pick(imgs, 6, rng)
    if not photos:
        return
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for m in photos:
            dst = os.path.join(tmp, f"m{m['id']}.jpg")
            download(m["id"], dst)
            paths.append(dst)
        out = os.path.join(tmp, f"{key}_bild_{today}.jpg")
        res = subprocess.run([sys.executable, os.path.join(HERE, "make_reel.py"), "--category", key, "--counter", "0",
                              "--still", "--out", out, *paths], capture_output=True, text=True)
        if res.returncode != 0 or not os.path.exists(out):
            print(f"{label}: kein sauberes Foto für das Feed-Bild")
            return
        chosen = next((ln.split(":", 1)[1].strip() for ln in res.stdout.splitlines() if ln.startswith("gewählt:")), "")
        used = [m["id"] for m, pth in zip(photos, paths) if os.path.basename(pth) == chosen]
        ingest(out, areas.split(",")[0], "bild", today, used)
        print(f"{label}: Feed-Bild erstellt")


def blog_reels(today):
    """Jeder Blogbeitrag bekommt einmalig ein Reel (Story-Grafik mit ruhiger Kamerafahrt) – fertig zum Teilen."""
    try:
        posts = json.loads(urllib.request.urlopen(urllib.request.Request(BLOG_JSON, headers={"User-Agent": "LexLines-Content/1.0"}),
                                                  timeout=60).read())["posts"]
        done = set(json.loads(api_request(f"{API}?refs=blog")).get("refs", []))
    except Exception as e:  # noqa: BLE001
        print("Blog-Reels übersprungen:", e)
        return
    for p in posts:
        if p["slug"] in done:
            continue
        if TOPIC_AREA.get(p["topic"]) in PAUSIERT or TOPIC_AREA.get(p["topic"]) == "haar":   # Haarpigmentierung: Info-Reels statt Blog-Standbild (haar_reels.py)
            continue
        with tempfile.TemporaryDirectory() as tmp:
            img = os.path.join(tmp, "s.jpg")
            try:
                with open(img, "wb") as f:
                    f.write(urllib.request.urlopen(urllib.request.Request(p["story"], headers={"User-Agent": "LexLines-Content/1.0"}),
                                                   timeout=60).read())
            except Exception as e:  # noqa: BLE001
                print("Story-Grafik fehlt:", p["slug"], e)
                continue
            out = os.path.join(tmp, f"blog_{p['slug']}.mp4")
            L, fps = 9, 30
            n = L * fps
            ease = f"(3*pow(on/{n},2)-2*pow(on/{n},3))"
            vf = (f"scale=1620:2880:flags=lanczos,zoompan=z='1+0.07*{ease}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)*0.45':"
                  f"d={n}:s=1080x1920:fps={fps},fade=t=in:st=0:d=0.6,fade=t=out:st={L - 0.7}:d=0.7,format=yuv420p")
            run(["ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", img, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                 "-vf", vf, "-t", str(L), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                 "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", out])
            ingest(out, TOPIC_AREA.get(p["topic"], "pmu"), "blog", today, [], caption=p["title"], ref=p["slug"])
            print("Blog-Reel erstellt:", p["slug"])



def wunsch_reels(today):
    """In der Mediathek ausgewählte Dateien („Reel daraus erstellen“) in gewählter Reihenfolge schneiden."""
    try:
        reqs = json.loads(api_request(f"{API}?requests=1")).get("items") or []
    except Exception as e:  # noqa: BLE001
        print(f"Wunsch-Reels: Abruf nicht möglich ({e})")
        return
    for r in reqs:
        ids = [int(x) for x in str(r["media_ids"]).split(",") if x.strip().isdigit()]
        key = r["area"] if r["area"] in ("tattoo", "haar", "pmu") else "tattoo"
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for mid in ids:
                dst = os.path.join(tmp, f"m{mid}")
                try:
                    download(mid, dst)
                except Exception:  # noqa: BLE001
                    continue
                kind = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "format=format_name",
                                       "-of", "csv=p=0", dst], stdout=subprocess.PIPE, universal_newlines=True).stdout
                ext = ".jpg" if any(k in kind for k in ("jpeg", "image2", "png", "webp")) else ".mp4"
                os.rename(dst, dst + ext)
                paths.append(dst + ext)
            kind = "story" if r.get("kind") == "story" else "reel"
            out = os.path.join(tmp, f"{key}_wunsch_{kind}_{r['id']}_{today}.mp4")
            status, note, cid = 2, "", 0
            if len(paths) >= 2:
                try:
                    run([sys.executable, os.path.join(HERE, "make_reel.py"), "--category", key, "--counter", "0", "--style", "show",
                         "--max", str(len(paths)), "--keep-order", "--alle", "--min", "2",
                         *(["--story"] if kind == "story" else []), "--out", out, *paths])
                    res = ingest(out, key, kind, today, ids, caption="")
                    cid = int((res or {}).get("id") or 0)
                    status = 1
                except subprocess.CalledProcessError:
                    note = "Schnitt nicht möglich (Dateien zu dunkel/unscharf?)"
            else:
                note = "zu wenige Dateien"
            api_request(f"{API}?request_done={r['id']}",
                        data=urllib.parse.urlencode({"status": status, "cid": cid, "note": note}).encode(),
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
            print(f"Wunsch-{kind} {r['id']}: " + ("fertig" if status == 1 else note))

def haar_content(today, day_no):
    """Haarpigmentierung: nur geprüfte Vorher/Nachher-Paare und Info-Reels (haar_reels.py).
    Klappt etwas nicht, gibt es an dem Tag lieber nichts als einen Mix aus unpassenden Fotos."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            run([sys.executable, os.path.join(HERE, "haar_reels.py"), "--day", str(day_no), "--out-dir", tmp])
        except subprocess.CalledProcessError:
            print("Haarpigmentierung: heute kein Reel (Fehler beim Erstellen)")
            return False
        for kind, ext in (("reel", "mp4"), ("story", "mp4"), ("bild", "jpg")):
            out = os.path.join(tmp, f"haar_{kind}_{today}.{ext}")
            os.rename(os.path.join(tmp, f"{kind}.{ext}"), out)
            ingest(out, "haar", kind, today, [], caption="", poster_at=3.2)   # Vorschau: Nachher ist aufgedeckt
    return True


def main():
    if os.environ.get("NUR_HAAR") == "1":
        if "haar" in PAUSIERT:
            print("Haarpigmentierung pausiert (Vorgabe Alex 20.12.2026) – nichts erstellt")
            sys.exit(0)
        d = datetime.datetime.now(ZoneInfo("Europe/Berlin")).date()
        sys.exit(0 if haar_content(d.isoformat(), (d - datetime.date(2026, 1, 1)).days) else 1)
    import analyze
    print("Blick-in-die-Kamera-Erkennung:", "aktiv" if analyze.camera_check_ready() else "nicht verfügbar")
    now = datetime.datetime.now(ZoneInfo("Europe/Berlin")).date()
    today = now.isoformat()
    wunsch_reels(today)
    if os.environ.get("NUR_WUENSCHE") == "1":
        return
    day_no = (now - datetime.date(2026, 1, 1)).days
    rng = random.Random(today)
    run_start = datetime.datetime.now(ZoneInfo("Europe/Berlin")).strftime("%Y-%m-%d %H:%M:%S")
    blog_reels(today)  # zuerst: schnell und unabhängig vom Material
    for key, (label, areas, _titles) in CATEGORIES.items():
        if key in PAUSIERT:
            print(f"{label}: pausiert (Vorgabe Alex 20.12.2026) – keine Reels, Stories oder Bilder")
            continue
        if key == "haar":
            haar_content(today, day_no)
            continue
        all_items = list_media(areas)
        items, rest_days = rested(all_items, SHOW_N * 4, today)
        print(f"{label}: {len(items)} von {len(all_items)} Dateien frei"
              + (f" (seit mindestens {rest_days} Tagen nicht gezeigt)" if rest_days else " (Sperre aufgehoben – zu wenig Material)"))
        if len(items) < 2:
            print(f"{label}: zu wenig Material ({len(items)}), übersprungen")
            continue
        taken = set()
        anzahl = max(1, min(20, int(_ANZ))) if _ANZ else QUOTA[key]
        for v in range(anzahl):
            # Format wechselt: meist Foto-Show im Vollbild (Kamerafahrten), jeder dritte Reel als Raster-Schnitt
            style = "grid" if (day_no + v) % 3 == 2 else "show"
            want = SHOW_N if style == "show" else GRID_N
            pool = [m for m in items if m["id"] not in taken]
            if v > 0 and len(pool) < want:
                print(f"{label}: kein frisches Material mehr nach {v} Reels")
                break
            pool = pool or items
            # Permanent Make-up: Augenbrauen und Lippen nie im selben Reel mischen
            subs = {}
            for m in pool:
                if m.get("sub"):
                    subs.setdefault(m["sub"], []).append(m)
            if key == "pmu" and subs:
                big = sorted(subs.items(), key=lambda kv: -len(kv[1]))
                sub_key = big[v % len(big)][0] if len(big[v % len(big)][1]) >= 4 else big[0][0]
                pool = subs[sub_key]
                print(f"{label}: Reel aus {'Augenbrauen' if sub_key == 'brauen' else 'Lippen'}")
            photos = [m for m in pool if str(m["mime"]).startswith("image")]
            videos = [m for m in pool if str(m["mime"]).startswith("video")]
            # Kandidaten großzügig laden – die Analyse sortiert Text, Collagen, Unschärfe und Ausschuss aus
            chosen = pick(photos, want * 2, rng)
            # fehlen saubere Fotos, entsprechend mehr Videos laden
            chosen += pick(videos, max(4, want // 2) + max(0, want * 2 - len(chosen)), rng)
            reel_items = chosen
            keep_order = False
            # Serie (fortlaufende Dateinamen, z. B. IMG_1102a/1103b/1104c = dieselbe Sitzung): noch nie verwendete Serie
            # wird als eigener Reel in Aufnahme-Reihenfolge geschnitten – erzählt den Ablauf statt Einzelbilder
            fresh = [x for x in SERIES.get(areas, []) if int(x["used"]) == 0 and not set(x["ids"]) & taken]
            if fresh and (v == 0 or rng.random() < 0.5):
                ser = rng.choice(fresh)
                by_id = {m["id"]: m for m in items}
                reel_items = [by_id.get(i) or {"id": i, "mime": mm} for i, mm in zip(ser["ids"], ser["mimes"])]
                keep_order = True
                chosen = reel_items + chosen[: max(0, 8 - len(reel_items))]   # Story-Kandidaten auffüllen
                print(f"{label}: Serie aus {len(ser['ids'])} Dateien (IDs {ser['ids'][0]}–{ser['ids'][-1]})")
            # Story: eigene Kandidaten, die nicht im Reel vorkommen (Videos zuerst) – make_reel nimmt den ersten sauberen
            reel_ids = {m["id"] for m in reel_items}
            story_pool = [m for m in pool if m["id"] not in reel_ids and m["id"] not in taken]
            story_items = pick([m for m in story_pool if str(m["mime"]).startswith("video")], 4, rng) \
                + pick([m for m in story_pool if str(m["mime"]).startswith("image")], 4, rng)
            if not story_items:
                story_items = (list(reversed(chosen)))[:8]
            taken |= {m["id"] for m in chosen} | {m["id"] for m in story_items}
            counter = day_no * (PER_RUN + 1) * 4 + v * (PER_RUN + 1)
            with tempfile.TemporaryDirectory() as tmp:
                paths = {}
                for m in {m["id"]: m for m in reel_items + story_items}.values():
                    ext = ".mp4" if str(m["mime"]).startswith("video/") else ".jpg"
                    dst = os.path.join(tmp, f"m{m['id']}{ext}")
                    download(m["id"], dst)
                    paths[m["id"]] = dst
                reel = os.path.join(tmp, f"{key}_reel_{today}_{v + 1}.mp4")
                try:
                    used_ids = run_reel([sys.executable, os.path.join(HERE, "make_reel.py"), "--category", key, "--counter", str(counter),
                                         "--style", style, "--max", str(want), *(["--keep-order", "--min", "3"] if keep_order else []),
                                         "--out", reel, *[paths[m["id"]] for m in reel_items]])
                except subprocess.CalledProcessError:
                    print(f"{label}: Reel {v + 1} nicht möglich (zu wenig brauchbares Material)")
                    continue
                ingest(reel, areas.split(",")[0], "reel", today, used_ids or [m["id"] for m in reel_items])
                if v < 2:
                    story = os.path.join(tmp, f"{key}_story_{today}_{v + 1}.mp4")
                    try:
                        story_ids = run_reel([sys.executable, os.path.join(HERE, "make_reel.py"), "--category", key,
                                              "--counter", str(counter + PER_RUN), "--story", "--out", story,
                                              *[paths[m["id"]] for m in story_items]])
                        ingest(story, areas.split(",")[0], "story", today, story_ids)
                    except subprocess.CalledProcessError:
                        pass
                print(f"{label}: Reel {v + 1} ({style}) erstellt")

        if not ba_content(key, label, areas, today, rng):
            feed_image(key, label, areas, items, today, rng)

    if not PREVIEW and os.environ.get("AUFRAEUMEN") == "1":
        # Nur auf ausdrücklichen Wunsch: ältere, nicht gepostete Clips entfernen (Standard: alles bleibt erhalten)
        body = urllib.parse.urlencode({"before": run_start}).encode()
        res = json.loads(api_request(f"{API}?purge=1", data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"}))
        print("alte Clips entfernt:", res.get("deleted"))


if __name__ == "__main__":
    main()
