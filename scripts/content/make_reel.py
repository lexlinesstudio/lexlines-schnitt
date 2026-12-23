#!/usr/bin/env python3
"""Lex Lines Reel-Schnitt im Raster (9:16, 1080×1920, 30 fps, ohne Ton – Musik kommt in Instagram dazu).

Aufbau jeder Karte: drei horizontale Blöcke mit feinen schwarzen Fugen.
  oben   – Szene A
  mitte  – Szene B, beruhigt (abgedunkelt, weich), darauf ein oder zwei Wörter untereinander
  unten  – Szene C
Alle drei Blöcke stammen aus derselben Datei, damit sie zusammenpassen:
  Video → drei verschiedene gute Momente (aus der Analyse), Foto → Gesamtbild / Ausschnitt / Detail.
  Collage mit waagerechter Trennlinie → obere Hälfte oben, untere Hälfte unten.
  Collage mit senkrechter Trennlinie → wird im breiten Block vollständig nebeneinander gezeigt.
Jeder Block hat eine eigene ruhige Bewegung, die Blöcke erscheinen leicht versetzt.
Vor dem Schnitt wird jede Datei analysiert (analyze.py); unbrauchbare Dateien fallen raus,
die stärkste Datei eröffnet den Reel.

Corporate Identity: Schwarz #0b0b0b, Gold #b8955a, Weiß; Lato Light mit Buchstabenabstand,
Wortmarke in Italiana; Abschlusskarte mit Wortmarke, Kategorie, lexlines.de · Kornwestheim.

Aufruf:
  make_reel.py --category tattoo --counter 120 --out reel.mp4 quelle1 quelle2 ...
  make_reel.py --category haar --counter 7 --story --out story.mp4 quelle
"""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from analyze import skin_ratio, analyze, free_region  # noqa: E402
from texts import LABELS, spaced  # noqa: E402

# Fester Claim je Kategorie (immer gleich, Wunsch Alex 08.12.2026)
CLAIM = {"tattoo": ("Tattoos", "made with passion"), "haar": ("Haarpigmentierung", "made with precision"),
         "pmu": ("Permanent Make-up", "made with precision")}

W, H, FPS = 1080, 1920, 30
GAP = 8
ROWS = [636, 632, 636]                      # oben, mitte, unten (+ 2 Fugen = 1920)
ROW_Y = [0, ROWS[0] + GAP, ROWS[0] + ROWS[1] + 2 * GAP]
GOLD = "0xB8955A"
FONTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
LATO = os.path.join(FONTS, "Lato-Light.ttf")
SERIF = os.path.join(FONTS, "Italiana-Regular.ttf")
# Technische Aufbereitung (kein KI-Neuzeichnen): leicht entrauschen + nachschärfen, gleich für alle Bilder
CLEAN = "hqdn3d=1.2:1.2:2:2,unsharp=5:5:0.55:5:5:0"
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}
CARD, STORY, END_LEN, XF, OVER = 3.9, 6.5, 2.6, 0.6, 1.14
MOVES = ["pan_lr", "push", "pan_rl", "pull", "tilt_down", "tilt_up"]
TRANSITIONS = ["fade", "smoothleft", "fadeblack", "smoothup", "dissolve", "wipeleft"]


def run(cmd, timeout=300):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1500:])


def esc(path):
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def textfile(tmp, name, text):
    p = os.path.join(tmp, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return esc(p)


def region(info, row, zoom):
    """Ausschnitt (x, y, w, h) im Quellbild für einen Block – richtet sich nach Collage und Bildschwerpunkt."""
    sw, sh = info["w"], info["h"]
    x0, y0, rw, rh = 0, 0, sw, sh
    split_h = info["split"] == "h" and row != 1
    if split_h:                                # Collage oben/unten: obere Hälfte oben, untere unten
        cut = int(sh * info["split_at"])
        if row == 0:
            rh = cut
        else:
            y0, rh = cut, sh - cut
    aspect = W / ROWS[row]
    cw = min(rw, rh * aspect) / zoom
    ch = cw / aspect
    fx, fy = info["focus"]
    if split_h:
        fy = 0.5
    cx = x0 + rw * fx - cw / 2
    cy = y0 + rh * fy - ch / 2
    cx = min(max(cx, x0), x0 + rw - cw)
    cy = min(max(cy, y0), y0 + rh - ch)
    return int(cx) // 2 * 2, int(cy) // 2 * 2, max(2, int(cw) // 2 * 2), max(2, int(ch) // 2 * 2)


def move(m, L, rh):
    """Ruhige Bewegung mit weichem Anlauf; Eingang ist auf 114 % des Blocks skaliert."""
    p = f"min(t/{L:.2f},1)"
    e = f"(3*{p}*{p}-2*{p}*{p}*{p})"
    if m == "pan_lr":
        return f"crop={W}:{rh}:x='(iw-{W})*{e}':y='(ih-{rh})/2'"
    if m == "pan_rl":
        return f"crop={W}:{rh}:x='(iw-{W})*(1-{e})':y='(ih-{rh})/2'"
    if m == "tilt_down":
        return f"crop={W}:{rh}:x='(iw-{W})/2':y='(ih-{rh})*{e}'"
    if m == "tilt_up":
        return f"crop={W}:{rh}:x='(iw-{W})/2':y='(ih-{rh})*(1-{e})'"
    n = int(L * FPS)
    pe = f"(3*pow(min(on/{n},1),2)-2*pow(min(on/{n},1),3))"
    z = f"1+0.12*{pe}" if m == "push" else f"1.12-0.12*{pe}"
    return f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{rh}:fps={FPS}"


def middle_text(tmp, idx, word, line, clock, L):
    """Ein oder zwei Wörter untereinander im mittleren Block, Goldlinie, Zeile, Wortmarke."""
    top, rh = ROW_Y[1], ROWS[1]
    lat, ser = esc(LATO), esc(SERIF)
    parts = word.split("   ")                 # spaced() trennt Wörter mit drei Leerzeichen

    def alpha(d):
        return f"if(lt(t,{d}),0,if(lt(t,{d + 0.6}),(t-{d})/0.6,if(gt(t,{L - 0.4:.2f}),max(0,({L:.2f}-t)/0.4),1)))"

    out = []
    lines = parts if len(parts) == 2 else [word]
    size = 66 if len(lines) == 2 else 60
    block_h = len(lines) * (size + 22) + 26 + 50
    y = top + (rh - block_h) // 2
    if clock:
        fc = textfile(tmp, f"c{idx}.txt", clock)
        out.append(f"drawtext=fontfile='{lat}':textfile='{fc}':fontsize=30:fontcolor={GOLD}:alpha='{alpha(0.35)}':x=(w-text_w)/2:y={y - 58}")
    for k, ln in enumerate(lines):
        f = textfile(tmp, f"w{idx}_{k}.txt", ln)
        out.append(f"drawtext=fontfile='{lat}':textfile='{f}':fontsize={size}:fontcolor=white:alpha='{alpha(0.45 + 0.18 * k)}':"
                   f"x=(w-text_w)/2:y={y}:shadowcolor=black@0.35:shadowx=0:shadowy=2")
        y += size + 22
    out.append(f"drawbox=x={(W - 70) // 2}:y={y + 6}:w=70:h=2:color={GOLD}:t=fill:enable='between(t,0.9,{L - 0.4:.2f})'")
    f2 = textfile(tmp, f"l{idx}.txt", line)
    out.append(f"drawtext=fontfile='{lat}':textfile='{f2}':fontsize=34:fontcolor=white@0.88:alpha='{alpha(1.0)}':"
               f"x=(w-text_w)/2:y={y + 34}")
    fm = textfile(tmp, "wm.txt", spaced("Lex Lines"))
    out.append(f"drawtext=fontfile='{ser}':textfile='{fm}':fontsize=24:fontcolor=white@0.62:x=(w-text_w)/2:y={top + rh - 54}")
    return out


def card(src, info, dst, L, moves, word, line, clock, tmp, idx):
    is_photo = info["kind"] == "photo"
    tone = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if info["hdr"] else "")
    zooms = [1.0, 1.35, 1.75] if is_photo else [1.0, 1.2, 1.4]
    if info["split"] == "v":
        zooms = [1.0, 1.0, 1.0]                # Collage nebeneinander: immer ganz zeigen
    inputs, chains = [], []
    moments = info["moments"]
    for r in range(3):
        if is_photo:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{L:.2f}", "-i", src]
        else:
            start = moments[r % len(moments)] if len(moments) > 1 else r * 1.3
            start = max(0.0, min(start, max(0.0, info["duration"] - L)))
            inputs += ["-ss", f"{start:.2f}", "-t", f"{L:.2f}", "-i", src]
        x, y, cw, ch = region(info, r, zooms[r])
        rh = ROWS[r]
        calm = ",eq=brightness=-0.24:saturation=0.7,gblur=sigma=2.6" if r == 1 else ""
        delay = 0.12 * r
        chains.append(
            f"[{r}:v]{tone}fps={FPS},crop={cw}:{ch}:{x}:{y},scale={int(W * OVER) // 2 * 2}:{int(rh * OVER) // 2 * 2}:flags=lanczos,"
            f"{move(moves[r], L, rh)},setsar=1,eq=contrast=1.06:saturation=0.9,colorbalance=rs=0.02:bs=-0.025{calm},"
            f"fade=t=in:st={delay:.2f}:d=0.45,format=yuv420p[r{r}]")
    fc = ";".join(chains)
    fc += (f";color=c=0x0b0b0b:s={W}x{H}:r={FPS}:d={L:.2f}[bg]"
           f";[bg][r0]overlay=0:{ROW_Y[0]}:shortest=1[a];[a][r1]overlay=0:{ROW_Y[1]}:shortest=1[b];[b][r2]overlay=0:{ROW_Y[2]}:shortest=1,"
           + ",".join(middle_text(tmp, idx, word, line, clock, L)) + ",noise=alls=3:allf=t,format=yuv420p[v]")
    run(["ffmpeg", "-y", *inputs, "-filter_complex", fc, "-map", "[v]", "-an", "-t", f"{L:.2f}",
         "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18", dst])


SHOW_PHOTO, SHOW_VIDEO, SHOW_XF = 2.7, 3.0, 0.75
SHOW_TRANS = ["fade", "smoothleft", "smoothup", "fadeblack", "smoothright", "dissolve"]


def gradient_bottom(tmp):
    """Weicher dunkler Verlauf unten, nur hinter Schlagwörtern."""
    path = os.path.join(tmp, "grad_bottom.png")
    if not os.path.exists(path):
        a = "255*0.62*pow(clip((Y-H*0.58)/(H*0.30),0,1),1.1)"
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:d=1", "-vf",
             f"format=rgba,geq=r=0:g=0:b=0:a='{a}'", "-frames:v", "1", path])
    return path


def camera(info, L):
    """Kameraführung je Motiv. Wenn das Bild Text enthält, wird vorher auf den textfreien Bereich beschnitten.
    Querformat → Schwenk zum Bildschwerpunkt; Hochformat → weiches Heranfahren mit leichtem Drift zum Motiv
    (gelegentlich Herausfahren). Liefert die Filterkette ab dem Eingangsbild."""
    pre = ""
    w, h = info["w"], info["h"]
    fx, fy = info["focus"]
    t, b, l, r = info.get("borders") or (0, 0, 0, 0)
    if t or b or l or r:                       # Balken/Ränder abschneiden
        bx, by = int(l * w) // 2 * 2, int(t * h) // 2 * 2
        bw, bh = max(2, int((1 - l - r) * w) // 2 * 2), max(2, int((1 - t - b) * h) // 2 * 2)
        pre = f"crop={bw}:{bh}:{bx}:{by},"
        w, h = bw, bh
    reg = info.get("region")
    if reg and reg != (0.0, 0.0, 1.0, 1.0):
        rx, ry, rw, rh = (int(reg[0] * w) // 2 * 2, int(reg[1] * h) // 2 * 2,
                          max(2, int(reg[2] * w) // 2 * 2), max(2, int(reg[3] * h) // 2 * 2))
        pre += f"crop={min(rw, w)}:{min(rh, h)}:{min(rx, max(0, w - rw))}:{min(ry, max(0, h - rh))},"
        w, h, fx, fy = min(rw, w), min(rh, h), 0.5, 0.5
    fx, fy = min(max(fx, 0.2), 0.8), min(max(fy, 0.25), 0.75)
    n = int(L * FPS)
    pe = f"(3*pow(min(on/{n},1),2)-2*pow(min(on/{n},1),3))"
    aspect = w / max(h, 1)
    if aspect > 0.9:
        sw = int(round(1920 * aspect / 2)) * 2
        span = sw - W
        end = min(max(fx * sw - W / 2, 0), span)
        start = span - end if abs((span - end) - end) > 200 else (0 if end > span / 2 else span)
        p = f"min(t/{L:.2f},1)"
        e = f"(3*{p}*{p}-2*{p}*{p}*{p})"
        return (f"{pre}scale={sw}:1920:flags=lanczos,crop={W}:{H}:x='{start:.0f}+({end:.0f}-{start:.0f})*{e}':y=0", "pan")
    push = (info.get("_seed", 0) % 4) != 3
    z = f"1+0.18*{pe}" if push else f"1.18-0.18*{pe}"
    # Drift: Bildmitte wandert beim Fahren weich zum Schwerpunkt (beim Herausfahren umgekehrt)
    dx = f"(0.5+({fx:.3f}-0.5)*{pe})" if push else f"({fx:.3f}+(0.5-{fx:.3f})*{pe})"
    dy = f"(0.5+({fy:.3f}-0.5)*{pe})" if push else f"({fy:.3f}+(0.5-{fy:.3f})*{pe})"
    return (f"{pre}scale=1350:2400:force_original_aspect_ratio=increase:flags=lanczos,crop=1350:2400,"
            f"zoompan=z='{z}':x='(iw-iw/zoom)*{dx}':y='(ih-ih/zoom)*{dy}':d=1:s={W}x{H}:fps={FPS}",
            "push" if push else "pull")


def show_scene(src, info, dst, L, caption, tmp, idx):
    is_photo = info["kind"] == "photo"
    tone = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if info["hdr"] else "")
    if is_photo:
        inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{L:.2f}", "-i", src]
    else:
        start = max(0.0, min(info["moments"][0], max(0.0, info["duration"] - L)))
        inputs = ["-ss", f"{start:.2f}", "-t", f"{L:.2f}", "-i", src]
    cam, _kind = camera(info, L)
    base = (f"[0:v]{tone}fps={FPS},{cam},setsar=1,{CLEAN + ',' if is_photo else ''}eq=contrast=1.05:saturation=0.92,"
            f"colorbalance=rs=0.015:bs=-0.02,vignette=PI/5.5,noise=alls=2:allf=t,format=yuv420p")
    if not caption:
        fc = base + "[v]"
        extra = []
    else:
        word, line = caption
        lat, ser = esc(LATO), esc(SERIF)
        fw = textfile(tmp, f"sw{idx}.txt", word)
        fl = textfile(tmp, f"sl{idx}.txt", line)
        fm = textfile(tmp, "swm.txt", spaced("Lex Lines"))
        a1 = f"if(lt(t,0.5),0,if(lt(t,1.1),(t-0.5)/0.6,if(gt(t,{L - 0.5:.2f}),max(0,({L:.2f}-t)/0.5),1)))"
        a2 = f"if(lt(t,0.8),0,if(lt(t,1.4),(t-0.8)/0.6,if(gt(t,{L - 0.5:.2f}),max(0,({L:.2f}-t)/0.5),1)))"
        y = int(H * 0.79)
        fc = (base + "[b];[b][1:v]overlay=0:0:format=auto,"
              f"drawtext=fontfile='{lat}':textfile='{fw}':fontsize=50:fontcolor=white:alpha='{a1}':x=(w-text_w)/2:y={y}:"
              f"shadowcolor=black@0.35:shadowx=0:shadowy=2,"
              f"drawbox=x={(W - 64) // 2}:y={y + 74}:w=64:h=2:color={GOLD}:t=fill:enable='between(t,1.0,{L - 0.5:.2f})',"
              f"drawtext=fontfile='{lat}':textfile='{fl}':fontsize=34:fontcolor=white@0.9:alpha='{a2}':x=(w-text_w)/2:y={y + 100},"
              f"drawtext=fontfile='{ser}':textfile='{fm}':fontsize=26:fontcolor=white@0.7:alpha='{a1}':x=(w-text_w)/2:y=110,"
              "format=yuv420p[v]")
        extra = ["-loop", "1", "-i", gradient_bottom(tmp)]
    run(["ffmpeg", "-y", *inputs, *extra, "-filter_complex", fc, "-map", "[v]", "-an", "-t", f"{L:.2f}",
         "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18", dst])


def still_image(src, info, dst):
    """Feed-Bild 1080×1350, Ausschnitt zum Bildschwerpunkt, gleiche ruhige Farbgebung wie die Reels, ohne Text."""
    w, h = info["w"], info["h"]
    t, b, l, r = info.get("borders") or (0, 0, 0, 0)
    x0, y0 = l * w, t * h
    w, h = (1 - l - r) * w, (1 - t - b) * h
    fx, fy = info["focus"]
    cw, ch = (w, w * 5 / 4) if w * 5 / 4 <= h else (h * 4 / 5, h)
    cx = min(max(x0 + fx * w - cw / 2, x0), x0 + w - cw)
    cy = min(max(y0 + fy * h - ch / 2, y0), y0 + h - ch)
    vf = (f"crop={int(cw) // 2 * 2}:{int(ch) // 2 * 2}:{int(cx)}:{int(cy)},scale=1080:1350:flags=lanczos,{CLEAN},"
          "eq=contrast=1.05:saturation=0.92,colorbalance=rs=0.015:bs=-0.02,vignette=PI/6")
    run(["ffmpeg", "-y", "-i", src, "-vf", vf, "-frames:v", "1", "-q:v", "2", dst])


def end_card(dst, category, tmp):
    mark = textfile(tmp, "end1.txt", spaced("Lex Lines"))
    cat = textfile(tmp, "end2.txt", spaced(CLAIM[category][0]) + "   " + CLAIM[category][1])
    foot = textfile(tmp, "end3.txt", "lexlines.de  ·  Kornwestheim")
    a = "if(lt(t,0.3),0,min(1,(t-0.3)/0.6))"
    b = "if(lt(t,0.7),0,min(1,(t-0.7)/0.6))"
    vf = ",".join([
        f"drawtext=fontfile='{esc(SERIF)}':textfile='{mark}':fontsize=76:fontcolor=white:alpha='{a}':x=(w-text_w)/2:y=(h/2)-110",
        f"drawbox=x={(W - 90) // 2}:y={H // 2 - 8}:w=90:h=2:color={GOLD}:t=fill:enable='gte(t,0.6)'",
        f"drawtext=fontfile='{esc(LATO)}':textfile='{cat}':fontsize=30:fontcolor={GOLD}:alpha='{b}':x=(w-text_w)/2:y=(h/2)+30",
        f"drawtext=fontfile='{esc(LATO)}':textfile='{foot}':fontsize=30:fontcolor=white@0.7:alpha='{b}':x=(w-text_w)/2:y=h-260",
        "format=yuv420p",
    ])
    run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=0x0b0b0b:s={W}x{H}:r={FPS}:d={END_LEN}",
         "-vf", vf, "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18", dst])


def join(parts, lengths, transitions, out, xf=XF):
    if len(parts) == 1:
        run(["ffmpeg", "-y", "-i", parts[0], "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-map", "0:v", "-map", "1:a",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "10M", "-bufsize", "20M", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", out])
        return
    inputs, fc, prev, offset = [], [], "[0:v]", 0.0
    for p in parts:
        inputs += ["-i", p]
    for i in range(1, len(parts)):
        offset += lengths[i - 1] - xf
        fc.append(f"{prev}[{i}:v]xfade=transition={transitions[(i - 1) % len(transitions)]}:duration={xf}:offset={offset:.2f}[x{i}]")
        prev = f"[x{i}]"
    # stille Tonspur: Instagram nimmt Reels mit Audiospur zuverlässiger an (Musik kommt in Instagram dazu)
    run(["ffmpeg", "-y", *inputs, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-filter_complex", ";".join(fc),
         "-map", prev, "-map", f"{len(parts)}:a", "-shortest", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
         "-maxrate", "10M", "-bufsize", "20M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", out], timeout=600)


BA_V, BA_N, BA_XF = 2.8, 3.8, 0.8   # Vorher-Szene, Nachher-Szene, Wisch-Übergang


def ba_scene(src, info, dst, L, label, sub, tmp, idx):
    """Vorher- bzw. Nachher-Szene: gleiche ruhige Kamera für beide Bilder, damit der Vergleich ehrlich bleibt."""
    tone = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if info.get("hdr") else "")
    if info["kind"] == "photo":
        inputs = ["-loop", "1", "-framerate", str(FPS), "-t", f"{L:.2f}", "-i", src]
    else:
        start = max(0.0, min((info.get("moments") or [0.0])[0], max(0.0, info["duration"] - L)))
        inputs = ["-ss", f"{start:.2f}", "-t", f"{L:.2f}", "-i", src]
    fx, fy = info.get("focus") or (0.5, 0.5)
    fx, fy = min(max(fx, 0.15), 0.85), min(max(fy, 0.2), 0.8)
    n = int(L * FPS)
    lat, ser = esc(LATO), esc(SERIF)
    fl = textfile(tmp, f"bal{idx}.txt", spaced(label))
    fs = textfile(tmp, f"bas{idx}.txt", sub)
    fm = textfile(tmp, "bam.txt", spaced("Lex Lines"))
    a1 = f"if(lt(t,0.25),0,min(1,(t-0.25)/0.45))"
    y = int(H * 0.80)
    fc = (f"[0:v]{tone}fps={FPS},scale=1350:2400:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop=1350:2400:x='(iw-1350)*{fx:.3f}':y='(ih-2400)*{fy:.3f}',"
          f"zoompan=z='1+0.06*min(on/{n},1)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2':d=1:s={W}x{H}:fps={FPS},setsar=1,"
          f"{CLEAN},eq=contrast=1.04:saturation=0.95,vignette=PI/6,format=yuv420p[b];[b][1:v]overlay=0:0:format=auto,"
          f"drawtext=fontfile='{lat}':textfile='{fl}':fontsize=64:fontcolor=white:alpha='{a1}':x=(w-text_w)/2:y={y}:"
          "shadowcolor=black@0.35:shadowx=0:shadowy=2,"
          f"drawbox=x={(W - 64) // 2}:y={y + 92}:w=64:h=2:color={GOLD}:t=fill:enable='gte(t,0.5)',"
          f"drawtext=fontfile='{lat}':textfile='{fs}':fontsize=32:fontcolor=white@0.9:alpha='{a1}':x=(w-text_w)/2:y={y + 118},"
          f"drawtext=fontfile='{ser}':textfile='{fm}':fontsize=26:fontcolor=white@0.7:x=(w-text_w)/2:y=110,"
          "format=yuv420p[v]")
    run(["ffmpeg", "-y", *inputs, "-loop", "1", "-i", gradient_bottom(tmp), "-filter_complex", fc, "-map", "[v]", "-an",
         "-t", f"{L:.2f}", "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18", dst])


def ba_still(pair, dst, tmp):
    """Feed-Bild 1080×1350 mit Vorher und Nachher: Querformat-Motive übereinander, Hochformat nebeneinander."""
    (sv, iv), (sn, inn) = pair
    wide = (iv["w"] / max(iv["h"], 1) + inn["w"] / max(inn["h"], 1)) / 2 >= 0.9
    cw, ch = (1080, 673) if wide else (538, 1350)
    lat = esc(LATO)
    parts = []
    for k, (src, info, lab) in enumerate([(sv, iv, "VORHER"), (sn, inn, "NACHHER")]):
        fx, fy = info.get("focus") or (0.5, 0.5)
        lt = textfile(tmp, f"bst{k}.txt", spaced(lab))
        out = os.path.join(tmp, f"bs{k}.png")
        pre = [] if info["kind"] == "photo" else ["-ss", f"{(info.get('moments') or [0.0])[0]:.2f}"]
        vf = (f"scale={cw}:{ch}:force_original_aspect_ratio=increase:flags=lanczos,"
              f"crop={cw}:{ch}:x='(iw-{cw})*{min(max(fx, 0.1), 0.9):.3f}':y='(ih-{ch})*{min(max(fy, 0.1), 0.9):.3f}',"
              f"{CLEAN},eq=contrast=1.04:saturation=0.95,"
              f"drawbox=x=28:y={ch - 86}:w=8:h=8:color={GOLD}:t=fill,"
              f"drawtext=fontfile='{lat}':textfile='{lt}':fontsize=30:fontcolor=white:x=46:y={ch - 96}:"
              "box=1:boxcolor=black@0.35:boxborderw=12")
        run(["ffmpeg", "-y", *pre, "-i", src, "-vf", vf, "-frames:v", "1", out])
        parts.append(out)
    stack = "vstack" if wide else "hstack"
    pad = "pad=1080:1350:0:(oh-ih)/2:color=0x0b0b0b" if wide else "pad=1080:1350:(ow-iw)/2:0:color=0x0b0b0b"
    gap = "pad=iw:ih+4:0:0:color=0x0b0b0b" if wide else "pad=iw+4:ih:0:0:color=0x0b0b0b"
    run(["ffmpeg", "-y", "-i", parts[0], "-i", parts[1], "-filter_complex",
         f"[0:v]{gap}[a];[a][1:v]{stack}=inputs=2,{pad},format=yuvj420p[v]", "-map", "[v]", "-frames:v", "1", "-q:v", "2", dst])


def ba_main(a):
    if len(a.sources) != 2:
        sys.exit("--ba braucht genau zwei Dateien: vorher nachher")
    pair = []
    for src in a.sources:
        is_photo = os.path.splitext(src)[1].lower() in IMG_EXT
        info = analyze(src, is_photo)
        info.setdefault("kind", "photo" if is_photo else "video")
        pair.append((src, info))
    if a.still:
        with tempfile.TemporaryDirectory() as tmp:
            ba_still(pair, a.out, tmp)
        print("fertig:", a.out)
        return
    sub = CLAIM[a.category][0]
    with tempfile.TemporaryDirectory() as tmp:
        v = os.path.join(tmp, "v.mp4")
        nn = os.path.join(tmp, "n.mp4")
        end = os.path.join(tmp, "end.mp4")
        ba_scene(pair[0][0], pair[0][1], v, BA_V, "Vorher", sub, tmp, 0)
        ba_scene(pair[1][0], pair[1][1], nn, BA_N, "Nachher", CLAIM[a.category][1], tmp, 1)
        if a.story:
            join([v, nn], [BA_V, BA_N], ["wipeleft"], a.out, xf=BA_XF)
        else:
            end_card(end, a.category, tmp)
            join([v, nn, end], [BA_V, BA_N, END_LEN], ["wipeleft", "fade"], a.out, xf=BA_XF)
    print("fertig:", a.out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", nargs="+")
    ap.add_argument("--category", required=True, choices=list(LABELS))
    ap.add_argument("--counter", type=int, required=True, help="fortlaufender Textzähler (wechselt täglich)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--story", action="store_true")
    ap.add_argument("--report", help="Analyse als JSON speichern")
    ap.add_argument("--style", choices=["show", "grid"], default="show",
                    help="show = Foto-Show im Vollbild (Standard), grid = drei horizontale Blöcke")
    ap.add_argument("--max", type=int, default=7, help="höchstens so viele Szenen")
    ap.add_argument("--still", action="store_true", help="bestes textfreies Foto als Feed-Bild 4:5 (JPG)")
    ap.add_argument("--alle", action="store_true", help="Auswahl von Alex: Text/Collagen nicht aussortieren")
    ap.add_argument("--keep-order", action="store_true", help="Serie: Reihenfolge der Dateien beibehalten")
    ap.add_argument("--min", type=int, default=4, help="mindestens so viele saubere Szenen")
    ap.add_argument("--ba", action="store_true", help="Vorher/Nachher: genau zwei Dateien (vorher, nachher)")
    a = ap.parse_args()
    if a.ba:
        ba_main(a)
        return

    rng = random.Random(a.counter * 31 + len(a.category))
    trans = TRANSITIONS[:]
    rng.shuffle(trans)

    # 1) Analyse jeder Datei
    analysed = []
    for src in a.sources:
        is_photo = os.path.splitext(src)[1].lower() in IMG_EXT
        try:
            info = analyze(src, is_photo)
        except Exception as e:  # noqa: BLE001
            info = {"usable": False, "error": str(e)[-200:]}
        info["file"] = os.path.basename(src)
        print(f"Analyse {info['file']}: " + ("brauchbar" if info.get("usable") else "aussortiert")
              + (f", Collage {'nebeneinander' if info.get('split') == 'v' else 'übereinander'}" if info.get("split") else "")
              + (f", Qualität {info.get('score', 0):.2f}" if info.get("usable") else ""), file=sys.stderr)
        if info.get("usable"):
            analysed.append((src, info))
    if a.report:
        with open(a.report, "w", encoding="utf-8") as f:
            json.dump([i for _, i in analysed], f, ensure_ascii=False, indent=1, default=str)
    if not analysed:
        sys.exit("keine brauchbare Datei")
    if not a.keep_order:
        analysed.sort(key=lambda si: -si[1]["score"])   # stärkste Datei zuerst
    # Regeln von Alex:
    #  - Collagen (geteilte Bilder, 4er-Blöcke, Vorher/Nachher nebeneinander) nie in einer Show
    #  - Text im Bild: Kamera nur im textfreien Bereich; reicht der nicht, Datei weglassen
    #  - Fotos mit Kamerafahrten, dazwischen weiche Videoszenen aus derselben Kategorie
    keep, dropped = [], []
    # Haarpigmentierung: nur Aufnahmen mit Mensch/Kopf (Arbeit, Ergebnis) – reine Studio-Bilder nie allein
    if a.category == "haar" and not a.alle:
        mensch = []
        for src, info in analysed:
            sr = skin_ratio(src, info.get("kind") == "photo", float(info.get("duration") or 0))
            if sr >= 0.06:
                mensch.append((src, info))
            else:
                dropped.append(f"{info['file']} (kein Mensch im Bild, Haut {sr:.2f})")
        if len(mensch) < 2:
            sys.exit("Haarpigmentierung: zu wenig Aufnahmen mit Arbeit am Kopf")
        analysed = mensch
    for src, info in analysed:
        if a.alle:
            keep.append((src, info))
            continue
        if info.get("split"):
            dropped.append(f"{info['file']} (Collage)")
            continue
        if info.get("text"):
            reg = free_region(info.get("text_boxes") or [])
            if reg:
                rw, rh = reg[2] * info["w"], reg[3] * info["h"]
                ch = min(rh, rw * 16 / 9)
                cw = ch * 9 / 16
                if cw * ch >= 0.22 * info["w"] * info["h"]:
                    info["region"] = reg
                    keep.append((src, info))
                    continue
            dropped.append(f"{info['file']} (Text, kein freier Bereich)")
            continue
        keep.append((src, info))
    if dropped:
        print("nicht verwendet: " + ", ".join(dropped), file=sys.stderr)
    if a.still:
        photos = [x for x in keep if x[1]["kind"] == "photo" and not x[1].get("region")]
        if not photos:
            sys.exit("kein sauberes Foto")
        still_image(photos[0][0], photos[0][1], a.out)
        print("gewählt:", os.path.basename(photos[0][0]))
        print("fertig:", a.out)
        return
    serie = a.story and a.keep_order   # Story aus Alex' Auswahl: alle Dateien in seiner Reihenfolge
    if a.style == "grid" or (a.story and not serie):
        analysed = [x for x in keep if not x[1].get("region")]
    elif a.keep_order:
        analysed = keep[: a.max]
    else:
        photos = [x for x in keep if x[1]["kind"] == "photo"]
        videos = [x for x in keep if x[1]["kind"] == "video"]
        mixed = []
        while (photos or videos) and len(mixed) < a.max:
            slot = len(mixed) % 3
            if slot == 2 and videos:
                mixed.append(videos.pop(0))          # jede dritte Szene: weiche Videoszene
            elif photos:
                mixed.append(photos.pop(0))
            else:
                mixed.append(videos.pop(0))
        analysed = mixed
    analysed = analysed[: (1 if a.story and not serie else a.max)]
    if not analysed or (not a.story and len(analysed) < a.min):
        sys.exit("zu wenig saubere Motive (mindestens 4 ohne Text im Bild)")
    for k, (_s, info) in enumerate(analysed):
        info["_seed"] = a.counter + k

    claim = (spaced(CLAIM[a.category][0]), CLAIM[a.category][1])
    clock_card = rng.randrange(len(analysed)) if rng.random() < 0.5 else -1
    with tempfile.TemporaryDirectory() as tmp:
        parts, lengths, kinds, used_files = [], [], [], []
        shown = False
        for i, (src, info) in enumerate(analysed):
            dst = os.path.join(tmp, f"k{i:02d}.mp4")
            try:
                if a.story or a.style == "show":
                    if a.story and not serie:
                        L = STORY if info["kind"] == "photo" else min(STORY, max(2.2, info["duration"]))
                    else:
                        L = SHOW_PHOTO if info["kind"] == "photo" else min(SHOW_VIDEO, max(2.2, info["duration"]))
                    # Claim nur einmal: auf der ersten textfreien Szene (Abschlusskarte wiederholt ihn)
                    cap = claim if (not shown and not info.get("region")) else None
                    shown = shown or cap is not None
                    show_scene(src, info, dst, L, cap, tmp, i)
                else:
                    moves = rng.sample(MOVES, 3)
                    L = STORY if a.story else CARD
                    if info["kind"] == "video":
                        L = min(L, max(2.2, info["duration"]))
                    clock = f"{rng.randrange(8, 10):02d}:{rng.randrange(0, 60):02d}" if i == clock_card else ""
                    card(src, info, dst, L, moves, claim[0], claim[1], clock, tmp, i)
            except (RuntimeError, subprocess.TimeoutExpired) as e:
                print(f"übersprungen beim Schnitt: {info['file']} – {str(e)[-200:]}", file=sys.stderr)
                continue
            parts.append(dst)
            lengths.append(L)
            kinds.append(info["kind"])
            used_files.append(os.path.basename(src))
        if not parts:
            sys.exit("kein Schnitt möglich")
        # genau die verwendeten Dateien melden – nur die zählen als „schon gezeigt“
        print("verwendet:", ",".join(used_files))
        if not a.story:
            end = os.path.join(tmp, "end.mp4")
            end_card(end, a.category, tmp)
            parts.append(end)
            lengths.append(END_LEN)
        if a.style == "show" and (not a.story or serie):
            pool = SHOW_TRANS[:]
            rng.shuffle(pool)
            tr = []
            for k in range(1, len(parts)):
                incoming = kinds[k] if k < len(kinds) else "end"
                # Videoszenen und Abschluss weich einblenden, Fotos mit wechselnden ruhigen Übergängen
                tr.append(rng.choice(["fade", "dissolve"]) if incoming != "photo" else pool[k % len(pool)])
            join(parts, lengths, tr, a.out, xf=SHOW_XF)
        else:
            join(parts, lengths, trans, a.out)
    print("fertig:", a.out)


if __name__ == "__main__":
    main()
