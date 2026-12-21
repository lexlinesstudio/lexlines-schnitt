#!/usr/bin/env python3
"""Beat-genauer Schnitt für das Tattoo-Image-Video (Anzeige).

Musik wird hier selbst erzeugt (eigene Komposition, keine Lizenzfragen), 120 BPM = 0,5 s pro Schlag.
Jeder Schnitt und jede Einblendung liegt exakt auf einem Schlag:
  0–4 s    Intro (Flächen, Riser)        2 Szenen à 2 s, Wortmarke
  4 s      Drop (Kick setzt ein, Impact) Weißblitz
  4–12 s   Hauptteil                     8 Szenen à 1 s, Einblendungen auf Takt
  12–16 s  Aufruf                        2 Szenen à 2 s
  16–20 s  Abschlusskarte (CI: Schwarz, Gold, Weiß)

Plan-Datei (JSON, scripts/content/plans/<name>.json):
  {"clips": [{"id": 123, "t": 4.2}, {"id": 456}, ...]}   12 Einträge; t = Startsekunde im Video (Bilder: ohne t)
Ausgabe (out/): gewinnspiel_9x16.mp4, gewinnspiel_4x5.mp4, image_9x16.mp4, image_4x5.mp4, musik.wav
"""
import json
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
LATO = os.path.join(FONTS, "Lato-Light.ttf")
SERIF = os.path.join(FONTS, "Italiana-Regular.ttf")
MONT = os.path.join(FONTS, "Montserrat-Medium.ttf")
MONT_B = os.path.join(FONTS, "Montserrat-SemiBold.ttf")
W, H, FPS, SR = 1080, 1920, 30, 48000
BPM = 120
BEAT = 60 / BPM
TOTAL = 20.0
GOLD = (184, 149, 90)
SLOTS = [(0, 2), (2, 2)] + [(4 + k, 1) for k in range(8)] + [(12, 2), (14, 2)]
GRADE = "eq=contrast=1.06:saturation=0.9:gamma=0.98,colorbalance=rs=0.03:bs=-0.03:rh=0.02:bh=-0.02,unsharp=5:5:0.4:5:5:0"
OUT = "out"


# ---------------------------------------------------------------- Musik
def _env(n, a, d):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(a, 1e-4)) * np.exp(-t / d)


def kick(n=int(0.45 * SR)):
    t = np.arange(n) / SR
    f = 45 + 110 * np.exp(-t * 28)
    ph = 2 * np.pi * np.cumsum(f) / SR
    click = np.random.default_rng(1).normal(0, 1, n) * np.exp(-t * 400) * 0.15
    return (np.sin(ph) * np.exp(-t * 6.5) + click) * 0.95


def clap(n=int(0.3 * SR)):
    rng = np.random.default_rng(2)
    noise = rng.normal(0, 1, n)
    # Bandpass grob über Differenz zweier Glättungen
    a = np.convolve(noise, np.ones(4) / 4, "same") - np.convolve(noise, np.ones(40) / 40, "same")
    t = np.arange(n) / SR
    env = np.exp(-t * 18) + 0.6 * np.exp(-np.maximum(0, t - 0.012) * 30) * (t > 0.012)
    return a * env * 0.55


def hat(n=int(0.06 * SR), seed=3):
    noise = np.random.default_rng(seed).normal(0, 1, n)
    hp = noise - np.convolve(noise, np.ones(6) / 6, "same")
    return hp * np.exp(-np.arange(n) / SR * 70) * 0.22


def saw(freq, n, detune=(0.0,)):
    t = np.arange(n) / SR
    out = np.zeros(n)
    for d in detune:
        f = freq * (2 ** (d / 1200))
        out += 2 * ((t * f + np.random.default_rng(int(f)).random()) % 1) - 1
    return out / len(detune)


def lowpass(x, k):
    k = max(1, int(k))
    return np.convolve(x, np.ones(k) / k, "same")


def note(n):
    return 440 * 2 ** ((n - 69) / 12)


def music(path):
    N = int(TOTAL * SR)
    mix = np.zeros(N + SR)
    sc = np.ones(N + SR)            # Sidechain-Hüllkurve (Pumpen auf der Kick)
    bars = int(TOTAL / (4 * BEAT))
    # Akkorde a-Moll: Am – F – C – G (je Takt)
    prog = [(57, 60, 64), (53, 57, 60), (48, 52, 55), (55, 59, 62)]
    roots = [45, 41, 48, 43]
    bar_len = int(4 * BEAT * SR)
    for b in range(bars):
        s = b * bar_len
        ch = prog[b % 4]
        pad = sum(saw(note(m), bar_len, (-9, 0, 8)) for m in ch) / 3
        pad = lowpass(pad, 30 if b < 2 else 18)
        att = np.minimum(1, np.arange(bar_len) / (0.35 * SR))
        mix[s:s + bar_len] += pad * att * (0.16 if b < 8 else 0.12 * max(0, 1 - (b - 8) / 2))
    # Riser vor dem Drop (2–4 s)
    rs, re_ = int(2.0 * SR), int(4.0 * SR)
    n = re_ - rs
    rng = np.random.default_rng(7)
    noise = rng.normal(0, 1, n)
    k = np.linspace(40, 2, n).astype(int)
    riser = np.array([0.0] * n)
    for i in range(0, n, 512):
        seg = noise[i:i + 512]
        riser[i:i + 512] = seg - lowpass(seg, k[i])
    mix[rs:re_] += riser * np.linspace(0, 0.35, n) ** 2
    # Impact auf dem Drop (4 s) und am Ende des Hauptteils (16 s)
    for at, g in ((4.0, 1.0), (16.0, 0.8)):
        s = int(at * SR)
        n = int(1.6 * SR)
        t = np.arange(n) / SR
        boom = np.sin(2 * np.pi * np.cumsum(38 + 60 * np.exp(-t * 10)) / SR) * np.exp(-t * 2.2)
        mix[s:s + n] += boom * 0.8 * g
        mix[s:s + int(0.3 * SR)] += clap(int(0.3 * SR)) * 1.2 * g
    # Drums ab dem Drop bis 16 s
    K, C = kick(), clap()
    for i in range(int(4.0 / BEAT), int(16.0 / BEAT)):
        s = int(i * BEAT * SR)
        mix[s:s + len(K)] += K
        sc[s:s + int(0.25 * SR)] = np.minimum(sc[s:s + int(0.25 * SR)], 0.35 + 0.65 * (np.arange(int(0.25 * SR)) / (0.25 * SR)))
        if i % 2 == 1:
            mix[s:s + len(C)] += C
    for i in range(int(4.0 / (BEAT / 2)), int(16.0 / (BEAT / 2))):
        s = int(i * BEAT / 2 * SR + (0.012 * SR if i % 2 else 0))
        hh = hat(seed=i)
        mix[s:s + len(hh)] += hh * (1.0 if i % 2 else 0.6)
    # Sub-Bass ab dem Drop
    bass = np.zeros(N + SR)
    for b in range(2, 8):
        s = b * bar_len
        f = note(roots[b % 4] - 12)
        t = np.arange(bar_len) / SR
        bass[s:s + bar_len] += np.sin(2 * np.pi * f * t) * 0.42 + np.sin(4 * np.pi * f * t) * 0.06
    # Ausklang: Pad-Ton nach 16 s
    s = int(16 * SR)
    n = int(4 * SR)
    tail = sum(saw(note(m), n, (-7, 0, 7)) for m in prog[0]) / 3
    mix[s:s + n] += lowpass(tail, 24) * np.exp(-np.arange(n) / SR * 0.9) * 0.14
    # Sidechain auf Flächen + Bass, dann zusammen
    mix = mix * np.where(np.arange(N + SR) >= int(4 * SR), sc, 1.0) + bass * sc
    mix = mix[:N]
    # Fade-out letzte 0,8 s, sanfte Begrenzung
    mix[-int(0.8 * SR):] *= np.linspace(1, 0, int(0.8 * SR))
    mix = np.tanh(mix * 1.4) / np.tanh(1.4)
    mix = mix / np.max(np.abs(mix)) * 0.89
    st = np.stack([mix, mix], axis=1)
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((st * 32767).astype(np.int16).tobytes())


# ---------------------------------------------------------------- Bild
def run(cmd, timeout=600):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(" ".join(cmd[:6]) + "\n" + r.stderr[-2000:])


TONE = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
        "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,")


def clip(src, start, dur, dst, is_image, k, fx=0.5, fy=0.5, hdr=False, borders=(0, 0, 0, 0)):
    """Szene auf 1080×1920 füllen (Ausschnitt am Bildschwerpunkt), einheitliche Farbe, leichte Kamerabewegung."""
    frames = int(round(dur * FPS))
    zin = k % 2 == 0
    tone = TONE if hdr else ""
    cx, cy = f"(iw-ow)*{fx:.3f}", f"(ih-oh)*{fy:.3f}"
    t_, b_, l_, r_ = [min(0.3, max(0.0, float(x))) for x in borders]
    # schwarze Ränder (z. B. gepostete Bilder mit Balken) vorher wegschneiden
    pre = (f"crop=trunc(iw*{1 - l_ - r_:.3f}/2)*2:trunc(ih*{1 - t_ - b_:.3f}/2)*2:iw*{l_:.3f}:ih*{t_:.3f},"
           if (t_ + b_ + l_ + r_) > 0.005 else "")
    if is_image:
        z = f"1+0.06*on/{frames}" if zin else f"1.06-0.06*on/{frames}"
        vf = (f"{pre}scale={W * 2}:{H * 2}:force_original_aspect_ratio=increase,crop={W * 2}:{H * 2}:{cx}:{cy},"
              f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},{GRADE},format=yuv420p")
        cmd = ["ffmpeg", "-y", "-loop", "1", "-i", src, "-vf", vf, "-frames:v", str(frames)]
    else:
        zz = f"(1+0.05*t/{dur})" if zin else f"(1.05-0.05*t/{dur})"
        vf = (f"{tone}{pre}fps={FPS},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}:{cx}:{cy},"
              f"scale=w='trunc({W}*{zz}/2)*2':h='trunc({H}*{zz}/2)*2':eval=frame,crop={W}:{H},{GRADE},format=yuv420p")
        cmd = ["ffmpeg", "-y", "-ss", f"{start:.2f}", "-i", src, "-vf", vf, "-frames:v", str(frames)]
    run(cmd + ["-an", "-c:v", "libx264", "-preset", "medium", "-crf", "16", dst])


def end_card(dst):
    frames = int(4 * FPS)
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x0b0b0b:s={W}x{H}:r={FPS}", "-frames:v", str(frames),
         "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p", dst])


def tracked(draw, xy_center, text, font, fill, track):
    widths = [draw.textlength(c, font=font) for c in text]
    total = sum(widths) + track * (len(text) - 1)
    x = xy_center[0] - total / 2
    for c, w in zip(text, widths):
        draw.text((x, xy_center[1]), c, font=font, fill=fill, anchor="lm")
        x += w + track
    return total


def card(path, lines, w=W, h=H, shade=True):
    """Transparente Texttafel. lines: [(text, font, size, farbe, abstand, y_relativ_zur_mitte)]"""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if shade:
        g = Image.new("L", (1, 512))
        for y in range(512):
            g.putpixel((0, y), int(150 * (1 - abs(y - 256) / 256) ** 1.5))
        band = g.resize((w, 620))
        dark = Image.new("RGBA", (w, 620), (0, 0, 0, 255))
        dark.putalpha(band)
        img.alpha_composite(dark, (0, h // 2 - 310))
    d = ImageDraw.Draw(img)
    for text, fontfile, size, color, track, dy in lines:
        f = ImageFont.truetype(fontfile, size)
        if color == "gold":
            c = GOLD + (255,)
        else:
            c = (255, 255, 255, 255 if color == "white" else 190)
        tracked(d, (w / 2, h / 2 + dy), text, f, c, track)
    img.save(path)


def gold_line(path, w=W, h=H, dy=0):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(img).rectangle([w / 2 - 45, h / 2 + dy - 1, w / 2 + 45, h / 2 + dy + 1], fill=GOLD + (255,))
    img.save(path)


def overlays(version):
    """(start, ende, tafel) – alles auf Schlägen."""
    U = lambda s: s.upper()  # noqa: E731
    intro = [(0.5, 3.75, [("LEX LINES", SERIF, 96, "white", 18, -20), (U("Tattoo"), MONT, 36, "gold", 14, 75)])]
    end = [(16.5, 20.0, [("LEX LINES", SERIF, 92, "white", 18, -110), (U("Tattoo"), MONT, 34, "gold", 14, 20),
                         ("Kornwestheim · zwischen Stuttgart und Ludwigsburg", MONT, 27, "soft", 1, 380)])]
    if version == "gewinnspiel":
        main = [
            (4.0, 6.0, [(U("Tattoo-Gewinnspiel"), MONT_B, 62, "white", 8, 0)]),
            (6.0, 8.0, [(U("Hauptgewinn"), MONT, 38, "gold", 10, -75), ("700 €", MONT_B, 150, "white", 4, 40)]),
            (8.0, 10.0, [(U("Dazu"), MONT, 38, "gold", 10, -75), ("3 × 250 €", MONT_B, 130, "white", 4, 40)]),
            (10.0, 12.0, [(U("Für jede Teilnahme"), MONT, 38, "gold", 10, -75), ("20 %", MONT_B, 150, "white", 4, 40),
                          ("auf deinen nächsten Tattoo-Termin", MONT, 42, "white", 1, 160)]),
            (12.0, 16.0, [("1  Folge @lexlinestattoos", MONT, 54, "white", 1, -100),
                          ("2  Markiere 3 Freunde", MONT, 54, "white", 1, 0),
                          ("3  Trag dich ein", MONT, 54, "white", 1, 100)]),
        ]
        end[0][2].insert(2, (U("Jetzt teilnehmen"), MONT_B, 44, "white", 6, 150))
    else:
        main = [
            (4.0, 6.0, [(U("Dein Motiv"), MONT_B, 70, "white", 10, 0)]),
            (6.0, 8.0, [(U("Persönliche Beratung"), MONT_B, 60, "white", 8, 0)]),
            (8.0, 10.0, [(U("Jede Linie mit Ruhe gesetzt"), MONT_B, 52, "white", 6, 0)]),
            (10.0, 12.0, [(U("Fine Line · Realistik · Cover-up"), MONT_B, 46, "white", 4, 0)]),
            (12.0, 16.0, [(U("Deine 20 % warten"), MONT_B, 64, "white", 8, -40),
                          ("Ratenzahlung möglich", LATO, 40, "white", 1, 60)]),
        ]
        end[0][2].insert(2, (U("Jetzt Beratung sichern"), MONT_B, 44, "white", 6, 150))
    return intro + main + end


def compose(base, audio, version, fmt, tmp, dst):
    w, h = (W, H) if fmt == "9x16" else (W, 1350)
    items = overlays(version)
    inputs, chains = ["-i", base, "-i", audio], []
    crop = "" if fmt == "9x16" else f"crop={W}:1350:0:{(H - 1350) // 2},"
    chains.append(f"[0:v]{crop}setsar=1[v0]")
    last = "v0"
    for n, (a, b, lines) in enumerate(items):
        p = os.path.join(tmp, f"t_{version}_{fmt}_{n}.png")
        card(p, lines, w, h, shade=a < 16)
        inputs += ["-loop", "1", "-t", f"{TOTAL}", "-i", p]
        idx = 2 + n
        fi, fo = 0.18, 0.15
        chains.append(f"[{idx}:v]format=rgba,fade=t=in:st={a}:d={fi}:alpha=1,fade=t=out:st={b - fo}:d={fo}:alpha=1[o{n}]")
        chains.append(f"[{last}][o{n}]overlay=0:0:enable='between(t,{a},{b})'[v{n + 1}]")
        last = f"v{n + 1}"
    # Goldlinie auf der Abschlusskarte, Weißblitz auf dem Drop
    gl = os.path.join(tmp, f"gold_{fmt}.png")
    gold_line(gl, w, h, dy=-45)
    inputs += ["-loop", "1", "-t", f"{TOTAL}", "-i", gl]
    gi = 2 + len(items)
    chains.append(f"[{gi}:v]format=rgba,fade=t=in:st=17.0:d=0.4:alpha=1[gl]")
    chains.append(f"[{last}][gl]overlay=0:0:enable='gte(t,17.0)',"
                  f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:enable='between(t,4.0,4.07)',"
                  f"drawbox=x=0:y=0:w=iw:h=ih:color=white@0.35:t=fill:enable='between(t,4.07,4.13)',format=yuv420p[vout]")
    run(["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(chains), "-map", "[vout]", "-map", "1:a",
         "-t", f"{TOTAL}", "-r", str(FPS), "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-profile:v", "high",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", dst], timeout=1200)


def build(sources, outdir):
    """sources: 12 × (pfad, start, ist_bild[, info])"""
    os.makedirs(outdir, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        audio = os.path.join(outdir, "musik.wav")
        music(audio)
        parts = []
        for k, (srcdef, (_, dur)) in enumerate(zip(sources, SLOTS)):
            src, start, img = srcdef[:3]
            info = srcdef[3] if len(srcdef) > 3 else {}
            fx, fy = info.get("focus", (0.5, 0.5))
            p = os.path.join(tmp, f"c{k:02d}.mp4")
            clip(src, start, dur, p, img, k, fx, fy, info.get("hdr", False), info.get("borders", (0, 0, 0, 0)))
            parts.append(p)
        e = os.path.join(tmp, "end.mp4")
        end_card(e)
        parts.append(e)
        lst = os.path.join(tmp, "list.txt")
        with open(lst, "w") as f:
            f.writelines(f"file '{p}'\n" for p in parts)
        base = os.path.join(tmp, "base.mp4")
        run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", base])
        for version in ("gewinnspiel", "retargeting"):
            for fmt in ("9x16", "4x5"):
                dst = os.path.join(outdir, f"{version}_{fmt}.mp4")
                compose(base, audio, version, fmt, tmp, dst)
                print("fertig:", dst)


def auto_pick(daily, dl):
    """Ohne Plan: neueste Tattoo-Dateien analysieren und die 12 stärksten Szenen wählen.
    Videos bevorzugt (Studio-Momente), Fotos ergänzen. Keine Collagen, kein Text im Bild, keine Vorher/Nachher-Teile."""
    from analyze import analyze
    skip = {int(x) for x in os.environ.get("OHNE", "").replace(" ", "").split(",") if x}
    items = [m for m in daily.list_media("tattoo") if int(m["id"]) not in skip]   # ohne gesperrte, Paare und ausgeschlossene
    for m in items:
        m["id"] = int(m["id"])
    items.sort(key=lambda m: -m["id"])
    vids = [m for m in items if str(m.get("mime", "")).startswith("video/")][:int(os.environ.get("N_VIDEO", "36"))]
    imgs = [m for m in items if str(m.get("mime", "")).startswith("image/")][:int(os.environ.get("N_BILD", "24"))]
    good_v, good_i = [], []
    for m in vids + imgs:
        is_img = m in imgs
        p = os.path.join(dl, f"m{m['id']}" + (".jpg" if is_img else ".mp4"))
        try:
            daily.download(m["id"], p)
            info = analyze(p, is_img)
        except Exception as e:  # noqa: BLE001
            print("übersprungen", m["id"], e)
            continue
        if not info.get("usable") or info.get("text") or info.get("split"):
            os.remove(p)
            continue
        (good_i if is_img else good_v).append((info["score"], m["id"], p, info))
    good_v.sort(key=lambda x: -x[0])
    good_i.sort(key=lambda x: -x[0])
    print(f"brauchbar: {len(good_v)} Videos, {len(good_i)} Fotos")
    # Jede Datei nur einmal: 9 Videos (bester Moment) + 3 Fotos
    scenes = [(sc, mid, p, float(info["moments"][0]), False, info) for sc, mid, p, info in good_v[:9]]
    photos = [(sc, mid, p, 0.0, True, info) for sc, mid, p, info in good_i[:max(3, 12 - len(scenes))]]
    # stärkste Videos ins Intro (0, 1) und auf den Drop (2), Fotos im Hauptteil verteilt
    order = []
    want_photo = {5, 8, 10}
    for slot in range(len(SLOTS)):
        src = photos if (slot in want_photo and photos) or not scenes else scenes
        order.append(src.pop(0))
    for o in order:
        print("Szene:", o[1], "Foto" if o[4] else f"ab {o[3]:.1f}s", f"Qualität {o[0]:.2f}")
    return [(p, t, img, info) for _sc, _mid, p, t, img, info in order], [o[1] for o in order]


def main():
    sys.path.insert(0, HERE)
    import daily
    import datetime
    with tempfile.TemporaryDirectory() as dl:
        if os.environ.get("PLAN"):
            plan = json.load(open(os.path.join(HERE, "plans", os.environ["PLAN"].removesuffix(".json") + ".json")))
            clips = plan["clips"]
            assert len(clips) == len(SLOTS), f"Plan braucht {len(SLOTS)} Szenen, hat {len(clips)}"
            from analyze import analyze
            cache, sources, ids = {}, [], []
            for c in clips:
                mid = int(c["id"])
                is_img = "t" not in c
                if mid not in cache:
                    p = os.path.join(dl, f"m{mid}" + (".jpg" if is_img else ".mp4"))
                    daily.download(mid, p)
                    cache[mid] = (p, analyze(p, is_img))
                sources.append((cache[mid][0], float(c.get("t", 0)), is_img, cache[mid][1]))
                ids.append(mid)
        else:
            sources, ids = auto_pick(daily, dl)
        build(sources, OUT)
    if os.environ.get("ABLEGEN") == "1":
        day = datetime.date.today().isoformat()
        for name, cap in (("gewinnspiel_9x16", "Tattoo-Gewinnspiel Anzeige – Reel/Story 9:16 (Entwurf)"),
                          ("gewinnspiel_4x5", "Tattoo-Gewinnspiel Anzeige – Feed 4:5 (Entwurf)"),
                          ("retargeting_9x16", "Tattoo Retargeting – Reel/Story 9:16 (Entwurf)"),
                          ("retargeting_4x5", "Tattoo Retargeting – Feed 4:5 (Entwurf)")):
            daily.ingest(os.path.join(OUT, name + ".mp4"), "tattoo", "reel", day, [], caption=cap, poster_at=5.0)


if __name__ == "__main__":
    main()
