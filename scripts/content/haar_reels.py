#!/usr/bin/env python3
"""Haarpigmentierung: saubere Vorher/Nachher- und Info-Reels (1080×1920, 30 fps).

Grundregel (Alex, 16.12.2026): Ein Vorher wird NIE ohne das passende Nachher gezeigt.
Deshalb gibt es hier nur geprüfte Paare: Vorher und Nachher stecken in derselben Bilddatei (Ergebnis-Galerie
auf lexlines.de), die Szene deckt die Nachher-Seite immer auf und hält sie mindestens 2 Sekunden.
Es wird nichts am Ergebnis verändert und nichts erzeugt – nur vergrößert und angeordnet.

  haar_reels.py --quelle <Ordner public oder https://lexlines.de> --day 350 --out-dir aus/
  haar_reels.py --quelle … --reel maenner0 --out x.mp4
"""
import argparse
import os
import subprocess
import tempfile
import urllib.parse
import urllib.request

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
F = os.path.join(HERE, "fonts")
W, H, FPS = 1080, 1920, 30
INK, IVORY, ROSE, MUTED = (20, 20, 22), (250, 247, 242), (196, 150, 136), (190, 184, 178)
M = "media/smp-maenner/haarpigmentierung-maenner-"

# (v2-03 „Glatze“ bewusst nicht dabei: Vorher stark orange, Nachher grau – wirkt unehrlich.)
# Geprüfte Paare: (Datei, Trennrichtung, Trennstelle 0–1, Thema). v = links Vorher, rechts Nachher; h = oben/unten
PAARE = [
    (M + "v3-01.png", "v", .507, "Haarlinie und Oberkopf"),
    (M + "v2-07.png", "v", .481, "Geheimratsecken"),
    (M + "v2-09.png", "v", .498, "Haarlinie"),
    (M + "v2-02.png", "v", .518, "Lichter Oberkopf"),
    (M + "v2-04.png", "v", .480, "Haarlinie"),
    (M + "v2-08.png", "v", .514, "Lichter Oberkopf"),
    (M + "v2-12.png", "v", .499, "Haarlinie"),
    (M + "v2-06.png", "h", .473, "Lichter Wirbel"),
    (M + "v2-05.png", "v", .514, "Lichter Oberkopf"),
    (M + "v2-11.png", "v", .498, "Dichte am Oberkopf"),
    (M + "v2-10.png", "h", .503, "Lichter Scheitel"),
]
PAAR_FRAU = ("images/haarverdichtung_frauen/7.png", "v", .435, "Lichter Scheitel")
VIDEO = "media/smp-frauen/haarpigmentierung-prozess.mp4"
FOTO_MANN = "images/smp_männer/6a6bc4e3f982994d15163381.jpg"
FOTO_KOPF = "images/haarverdichtung_frauen/IMG_7168.JPG"
FOTO_FRAU = "images/haarverdichtung_frauen/Haarpigmentierung Frau Stuttgart12.jpg"
AUSSCHNITT = {FOTO_MANN: .72, FOTO_KOPF: .85, FOTO_FRAU: .3}   # immer Artist UND Arbeit am Kopf im Bild

# Antworten stammen aus den FAQ auf lexlines.de (src/data/faqHair.ts) – keine neuen Versprechen
FRAGEN = [
    ("Wie viele Sitzungen\nbrauche ich?", "In der Regel 3 bis 4,\nim Abstand von etwa\nzwei Wochen."),
    ("Wie lange hält das?", "In der Regel mehrere Jahre.\nDanach frischen wir\nbei Bedarf auf."),
    ("Wachsen dadurch\nHaare nach?", "Nein. Es ist eine optische\nVerdichtung, keine\nTransplantation."),
    ("Muss ich meine\nHaare rasieren?", "Nicht pauschal. Das hängt\nvon deinem Wunschlook ab."),
    ("Geht das auch bei\nGeheimratsecken?", "Ja, das ist ein häufiger\nWunsch. Wir planen die\nHaarlinie persönlich."),
    ("Geht das auch bei\nlängerem Haar?", "Ja. Wir setzen die Punkte\nzwischen dein\nvorhandenes Haar."),
]
_cache = {}
QUELLE = "https://lexlines.de"


def hole(rel):
    if rel in _cache:
        return _cache[rel]
    if QUELLE.startswith("http"):
        dst = os.path.join(tempfile.gettempdir(), "haar_" + str(abs(hash(rel))) + os.path.splitext(rel)[1])
        url = QUELLE.rstrip("/") + "/" + urllib.parse.quote(rel)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "LexLines-Content/1.0"}), timeout=90) as r, open(dst, "wb") as f:
            f.write(r.read())
    else:
        dst = os.path.join(QUELLE, rel)
    _cache[rel] = dst
    return dst


def ease(t, start, dur):
    x = min(max((t - start) / dur, 0), 1)
    return 1 - (1 - x) ** 3


def smooth(t, start, dur):
    x = min(max((t - start) / dur, 0), 1)
    return x * x * (3 - 2 * x)


def font(name, size):
    return ImageFont.truetype(os.path.join(F, name), size)


class Text:
    """Vorgerenderte Textebene (zentriert um x oder linksbündig ab x), erscheint weich von unten."""

    def __init__(self, text, size, y, x=W // 2, anchor="m", color=IVORY, serif=False, bold=False, track=0, at=0.0, lh=1.25):
        fnt = font("Italiana-Regular.ttf" if serif else f"Montserrat-{'SemiBold' if bold else 'Medium'}.ttf", size)
        lines = text.split("\n")
        self.lines = len(lines)
        widths = [fnt.getlength(s) + track * max(0, len(s) - 1) for s in lines]
        step = int(size * lh)
        w, h = int(max(widths)) + 24, step * len(lines) + size // 2
        assert w - 24 <= W - 100, f"Text zu breit ({w}): {text!r}"
        im = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(im)
        for i, s in enumerate(lines):
            px = 12 if anchor == "l" else (w - widths[i]) / 2
            if track:
                for ch in s:
                    d.text((px, i * step), ch, font=fnt, fill=255)
                    px += fnt.getlength(ch) + track
            else:
                d.text((px, i * step), s, font=fnt, fill=255)
        self.mask = np.asarray(im, np.float32)[..., None] / 255
        self.color, self.at, self.y = np.array(color, np.float32), at, y
        self.x = x - 12 if anchor == "l" else int(x - w / 2)
        self.h = step * len(lines)

    def draw(self, frame, t):
        a = ease(t, self.at, .6) if self.at > 0 else 1.0
        if a <= 0:
            return
        y = int(round(self.y + 26 * (1 - a)))
        h, w = self.mask.shape[:2]
        reg = frame[y:y + h, self.x:self.x + w]
        m = self.mask[:reg.shape[0], :reg.shape[1]] * a
        reg[:] = reg * (1 - m) + self.color * m


class Linie:
    def __init__(self, x, y, w, at, color=ROSE, h=3):
        self.x, self.y, self.w, self.at, self.color, self.h = x, y, w, at, color, h

    def draw(self, frame, t):
        n = int(self.w * ease(t, self.at, .6))
        if n:
            frame[self.y:self.y + self.h, self.x:self.x + n] = self.color


class Punkt:
    """Aufzählungszeichen: feiner Ring mit Häkchen."""

    def __init__(self, x, y, at):
        s = 4
        im = Image.new("L", (64 * s, 64 * s), 0)
        d = ImageDraw.Draw(im)
        d.ellipse((4 * s, 4 * s, 60 * s, 60 * s), outline=255, width=3 * s)
        d.line([(20 * s, 33 * s), (29 * s, 42 * s), (45 * s, 23 * s)], fill=255, width=4 * s, joint="curve")
        self.mask = np.asarray(im.resize((64, 64), Image.LANCZOS), np.float32)[..., None] / 255
        self.x, self.y, self.at = x, y, at

    def draw(self, frame, t):
        a = ease(t, self.at, .5)
        reg = frame[self.y:self.y + 64, self.x:self.x + 64]
        m = self.mask * a
        reg[:] = reg * (1 - m) + np.array(ROSE, np.float32) * m


def rund(w, h, r=30):
    im = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(im).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), r * 2, fill=255)
    return np.asarray(im.resize((w, h), Image.LANCZOS), np.float32)[..., None] / 255


def lade(rel, w, h, fx=.5, fy=.5):
    """Bild passend auf w×h beschneiden; 12 % Reserve für die ruhige Kamerafahrt."""
    im = ImageOps.exif_transpose(Image.open(hole(rel))).convert("RGB")
    s = max(w / im.width, h / im.height)
    im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x, y = int((im.width - w) * fx), int((im.height - h) * fy)
    im = im.crop((x, y, x + w, y + h))
    if s > 1.2:   # kleine Vorlagen: nur vorsichtig nachschärfen, keine Details erfinden
        a = np.asarray(im, np.float32)
        im = np.clip(a + .45 * (a - cv2.GaussianBlur(a, (0, 0), 2.2)), 0, 255)
    return np.asarray(im, np.float32)


def zoom(img, z, cx=.5, cy=.5):
    h, w = img.shape[:2]
    mat = np.float32([[z, 0, (1 - z) * w * cx], [0, z, (1 - z) * h * cy]])
    return cv2.warpAffine(img, mat, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)


class Foto:
    def __init__(self, rel, box, L, fx=.5, fy=.5):
        self.x, self.y, w, h = box
        self.img, self.mask, self.L = lade(rel, w, h, fx, fy), rund(w, h), L

    def draw(self, frame, t):
        h, w = self.img.shape[:2]
        reg = frame[self.y:self.y + h, self.x:self.x + w]
        reg[:] = reg * (1 - self.mask) + zoom(self.img, 1 + .06 * t / self.L) * self.mask


class Film:
    def __init__(self, rel, box, L, start=0.0):
        self.x, self.y, self.w, self.h = box
        self.mask = rund(self.w, self.h)
        n = int(L * FPS) + 2
        raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-ss", str(start), "-i", hole(rel), "-an", "-vf",
                              f"fps={FPS},scale={self.w}:{self.h}:force_original_aspect_ratio=increase:flags=lanczos,crop={self.w}:{self.h}:(iw-ow)/2:(ih-oh)*0.5,eq=saturation=0.92",
                              "-frames:v", str(n), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, check=True).stdout
        self.fr = np.frombuffer(raw, np.uint8).reshape(-1, self.h, self.w, 3)

    def draw(self, frame, t):
        # vor und zurück, falls die Szene länger ist als der Film
        n, i = len(self.fr), int(t * FPS)
        i %= max(1, 2 * n - 2)
        img = self.fr[i if i < n else 2 * n - 2 - i]
        reg = frame[self.y:self.y + self.h, self.x:self.x + self.w]
        reg[:] = reg * (1 - self.mask) + img * self.mask


class Paar:
    """Vorher steht, Nachher wird aufgedeckt – immer beide Seiten, immer dieselbe Datei."""
    AUF, DAUER = .9, 1.0

    def __init__(self, paar, box, L, auf=None):
        rel, self.dir, self.cut, _ = paar
        self.x, self.y, w, h = box
        self.auf = self.AUF if auf is None else auf
        assert L - self.auf - self.DAUER >= 2.0, "Nachher muss mindestens 2 s zu sehen sein"
        self.img, self.mask, self.L = lade(rel, w, h), rund(w, h), L
        self.zu = cv2.GaussianBlur(self.img, (0, 0), 45) * .22 + np.array(INK, np.float32) * .78   # noch verdeckte Seite

    def draw(self, frame, t):
        img = zoom(self.img, 1 + .035 * t / self.L, self.cut if self.dir == "v" else .5, self.cut if self.dir == "h" else .5)
        h, w = img.shape[:2]
        p = smooth(t, self.auf, self.DAUER)
        if p < 1:
            img = img.copy()
            size = w if self.dir == "v" else h
            c = int(size * self.cut)
            e = c + int((size - c) * p)
            if self.dir == "v":
                img[:, e:] = self.zu[:, e:]
            else:
                img[e:, :] = self.zu[e:, :]
            ln = slice(max(0, e - 2), e + 2)
            if self.dir == "v":
                img[:, ln] = ROSE
            else:
                img[ln, :] = ROSE
        reg = frame[self.y:self.y + h, self.x:self.x + w]
        reg[:] = reg * (1 - self.mask) + img * self.mask


_bg = None


def grund():
    """Ruhiger dunkler Grund mit feinen Kreislinien (wie auf lexlines.de)."""
    global _bg
    if _bg is None:
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        g = np.clip(1 - np.hypot((xx - W * .5) / 900, (yy - H * .42) / 1200), 0, 1)[..., None]
        _bg = np.array(INK, np.float32) + g * np.array((20, 18, 19), np.float32)
        im = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(im)
        for r in (520, 560):
            d.ellipse((W - 180 - r, -330 - r + 300, W - 180 + r, -330 + r + 300), outline=255, width=2)
            d.ellipse((120 - r, H - 120 - r, 120 + r, H - 120 + r), outline=255, width=2)
        m = np.asarray(im, np.float32)[..., None] / 255 * .13
        _bg = _bg * (1 - m) + np.array(ROSE, np.float32) * m
        _bg += np.random.default_rng(1).normal(0, 1.1, (H, W, 1)).astype(np.float32)   # gegen Farbstufen
    return _bg


def kopf():
    return Text("LEX LINES", 46, 160, serif=True, color=IVORY, track=12)


def s_paar(paar, titel, L=4.6, klein=None, erst=False):
    v = paar[1] == "v"
    c = paar[2]
    auf = Paar.AUF + Paar.DAUER * .55
    el = [kopf(), Text(titel, 84 if len(titel.split("\n")) == 1 else 76, 292 if "\n" not in titel else 246, serif=True, at=0 if erst else .1, lh=1.15),
          Paar(paar, (60, 470, 960, 960), L)]
    if v:
        el += [Text("VORHER", 36, 1462, x=int(60 + 960 * c / 2), bold=True, track=6, color=MUTED),
               Text("NACHHER", 36, 1462, x=int(60 + 960 * (c + 1) / 2), bold=True, track=6, color=ROSE, at=auf)]
    else:
        el += [Text("OBEN VORHER", 36, 1462, x=300, bold=True, track=5, color=MUTED),
               Text("UNTEN NACHHER", 36, 1462, x=780, bold=True, track=5, color=ROSE, at=auf)]
    if klein:
        el.append(Text(klein, 38, 1534, color=IVORY, at=auf + .3))
    return L, el


def s_liste(titel, punkte, bild, L=None, gap=.75):
    zwei = any("\n" in p for p in punkte)
    n = len(punkte)
    L = L or 1.0 + gap * n + 2.4
    el = [kopf(), Text(titel, 76, 246, serif=True, lh=1.15), Linie(W // 2 - 45, 446, 90, .2)]
    box = (60, 490, 960, 560)
    el.append(Film(bild, box, L, 1.9) if bild.endswith(".mp4") else Foto(bild, box, L, .5, AUSSCHNITT.get(bild, .3)))
    y, step = 1104, 112 if not zwei else 128
    for i, p in enumerate(punkte):
        at = .8 + gap * i
        two = "\n" in p
        el += [Punkt(96, y + i * step - 4, at), Text(p, 42, y + i * step - (18 if two else -2), x=190, anchor="l", at=at + .05, lh=1.2)]
    return L, el


def s_frage(q, a, bild, nr, L=3.9):
    el = [kopf(), Foto(bild, (60, 260, 960, 620), L, .5, AUSSCHNITT.get(bild, .3)) if not bild.endswith(".mp4") else Film(bild, (60, 260, 960, 620), L, 1.9),
          Text(q, 80, 950, serif=True, at=.1, lh=1.15), Linie(W // 2 - 45, 950 + (190 if "\n" in q else 104) + 24, 90, .5),
          Text(a, 46, 1216, at=.8, lh=1.36)]
    return L, el


def s_schluss(bild, L=4.2):
    """Einladung: kostenlos, unverbindlich, alle Fragen."""
    class Knopf:
        def __init__(s):
            im = Image.new("L", (1480, 232), 0)
            ImageDraw.Draw(im).rounded_rectangle((0, 0, 1479, 231), 116, fill=255)
            s.m = np.asarray(im.resize((740, 116), Image.LANCZOS), np.float32)[..., None] / 255

        def draw(s, f, t):
            a = ease(t, 1.7, .6)
            r = f[1430:1546, 170:910]
            r[:] = r * (1 - s.m * a) + np.array(ROSE, np.float32) * s.m * a
    el = [kopf(), Foto(bild, (60, 260, 960, 640), L, .5, AUSSCHNITT.get(bild, .3)), Text("Kostenlose Beratung", 88, 946, serif=True, at=.1),
          Linie(W // 2 - 45, 1078, 90, .4)]
    for i, p in enumerate(["Unverbindlich und persönlich", "Wir beantworten alle deine Fragen", "Ratenzahlung möglich"]):
        el += [Punkt(120, 1122 + i * 92, .6 + .3 * i), Text(p, 42, 1128 + i * 92, x=210, anchor="l", at=.65 + .3 * i)]
    el += [Knopf(), Text("lexlines.de", 46, 1457, bold=True, color=INK, at=1.8), Text("Zwischen Stuttgart und Ludwigsburg", 34, 1580, color=MUTED, at=2.0)]
    return L, el


def render(szenen, out, xf=.45):
    """Szenen mit weicher Überblendung zu MP4 (stille Tonspur; Musik kommt beim Posten in Instagram dazu)."""
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-shortest", "-c:v", "libx264", "-preset", "medium", "-crf", "19",
                          "-maxrate", "10M", "-bufsize", "20M", "-vf", "scale=out_color_matrix=bt709", "-colorspace", "bt709", "-color_primaries", "bt709",
                          "-color_trc", "bt709", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out], stdin=subprocess.PIPE)

    def bild(s, t):
        f = grund().copy()
        for e in s[1]:
            e.draw(f, t)
        return f
    n = int(xf * FPS)
    tail = []
    for i, s in enumerate(szenen):
        total = int(s[0] * FPS)
        last = i == len(szenen) - 1
        for k in range(total):
            f = bild(s, k / FPS)
            if not last and k >= total - n:
                tail.append(f)
                continue
            if tail:
                a = smooth(len_tail - len(tail) + 1, 0, len_tail + 1)
                f = tail.pop(0) * (1 - a) + f * a
            p.stdin.write(np.clip(f, 0, 255).astype(np.uint8).tobytes())
        len_tail = len(tail)
    p.stdin.close()
    if p.wait():
        raise RuntimeError("ffmpeg")


def reel(art, n=0):
    """n zählt die Durchgänge – so wechseln Paare und Fragen bei jeder Wiederholung."""
    P = lambda i: PAARE[i % len(PAARE)]  # noqa: E731
    if art.startswith("maenner"):
        k = int(art[7:]) * 3
        hook = ["Vorher und nachher", "Haarlinie neu gedacht", "Wieder mehr Dichte", "Der Unterschied"][int(art[7:])]
        tri = [P(k), P(k + 1), P(k + 2)]
        return [s_paar(tri[0], hook, klein=tri[0][3], erst=True), s_paar(tri[1], tri[1][3]), s_paar(tri[2], tri[2][3]), s_schluss(FOTO_MANN)]
    if art == "wasist":
        p = P(2 + n * 5)
        return [s_liste("Was ist\nHaarpigmentierung?", ["Feine Pigmentpunkte in der Kopfhaut", "Wirken wie kurz rasierte Haare", "Ohne OP und ohne Ausfallzeit", "Hält in der Regel mehrere Jahre"], VIDEO),
                s_paar(p, p[3]), s_schluss(FOTO_MANN)]
    if art == "fragen":
        fr = [FRAGEN[(n * 3 + i) % len(FRAGEN)] for i in range(3)]
        p = P(4 + n * 5)
        return [s_frage(*fr[0], FOTO_KOPF, 1), s_frage(*fr[1], VIDEO, 2), s_frage(*fr[2], FOTO_FRAU, 3), s_paar(p, p[3]), s_schluss(FOTO_MANN)]
    if art == "ablauf":
        p = P(0 + n * 5)
        return [s_liste("So läuft deine\nHaarpigmentierung ab", ["Kostenlose Beratung", "Haarlinie und Farbton planen", "3 bis 4 Sitzungen", "Etwa zwei Wochen Abstand"], FOTO_KOPF),
                s_paar(p, p[3]), s_schluss(FOTO_MANN)]
    if art == "frauen":
        return [s_paar(PAAR_FRAU, "Lichter Scheitel", klein="Haarpigmentierung für Frauen", erst=True),
                s_liste("Mehr Dichte\nfür dein Haar", ["Feine Punkte zwischen deinem Haar", "Die Kopfhaut scheint weniger durch", "Dein Haar bleibt lang", "Ohne OP und ohne Ausfallzeit"], VIDEO),
                s_schluss(FOTO_FRAU)]
    raise ValueError(art)


FOLGE = ["maenner0", "wasist", "maenner1", "fragen", "maenner2", "ablauf", "maenner3", "frauen"]


def story(day):
    p = PAARE[(day * 5 + 3) % len(PAARE)]
    return [s_paar(p, p[3], L=5.2, klein="Haarpigmentierung für Männer" if "maenner" in p[0] else None, erst=True), s_schluss(FOTO_MANN, 3.8)]


def feed(day, out):
    """Feed-Bild 1080×1350 mit beiden Seiten."""
    p = PAARE[(day * 5 + 8) % len(PAARE)]
    L, el = s_paar(p, p[3], erst=True)
    f = grund().copy()
    for e in el[1:]:   # ohne Kopfzeile (läge im Beschnitt; das Logo ist im Bild)
        e.draw(f, L - .6)
    Image.fromarray(np.clip(f[200:1550], 0, 255).astype(np.uint8)).save(out, quality=93)


def main():
    global QUELLE
    ap = argparse.ArgumentParser()
    ap.add_argument("--quelle", default=QUELLE)
    ap.add_argument("--reel")
    ap.add_argument("--n", type=int, default=0)
    ap.add_argument("--out")
    ap.add_argument("--day", type=int)
    ap.add_argument("--out-dir")
    a = ap.parse_args()
    QUELLE = a.quelle
    if a.reel:
        render(reel(a.reel, a.n), a.out)
        print("fertig:", a.out)
        return
    os.makedirs(a.out_dir, exist_ok=True)
    art = FOLGE[a.day % len(FOLGE)]
    render(reel(art, a.day // len(FOLGE)), os.path.join(a.out_dir, "reel.mp4"))
    render(story(a.day), os.path.join(a.out_dir, "story.mp4"))
    feed(a.day, os.path.join(a.out_dir, "bild.jpg"))
    print("Haar-Reel:", art)


if __name__ == "__main__":
    main()
