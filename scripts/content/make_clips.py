#!/usr/bin/env python3
"""Schneidet Mediathek-Material zu fertigen 9:16-Stories (Bild/Video) und Reels (Video).

Aufruf: make_clips.py <quelle> <zielordner> [--name BASIS]
- Foto  -> <name>.jpg (1080x1920, Ausschnitt in der Mitte)
- Video -> <name>_story.mp4 (max. 15 s) und <name>_reel.mp4 (max. 30 s), 1080x1920, 30 fps, ohne Ton
Benötigt ffmpeg und ffprobe im PATH. Keine Zusatzpakete.
"""
import argparse
import json
import os
import subprocess
import sys

W, H = 1080, 1920
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".heic"}
VID_EXT = {".mp4", ".mov", ".m4v"}


def run(args):
    subprocess.run(args, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", path],
        check=True, stdout=subprocess.PIPE, universal_newlines=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def photo(src, dst):
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    run(["ffmpeg", "-y", "-i", src, "-vf", vf, "-frames:v", "1", "-q:v", "3", dst])


def clip(src, dst, start, length):
    fade = 0.5
    vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},setsar=1,fps=30,"
          f"fade=t=in:st=0:d={fade},fade=t=out:st={max(length - fade, 0):.2f}:d={fade}")
    run(["ffmpeg", "-y", "-ss", f"{start:.2f}", "-i", src, "-t", f"{length:.2f}",
         "-vf", vf, "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "23",
         "-pix_fmt", "yuv420p", "-movflags", "+faststart", dst])


def video(src, outdir, base):
    total = duration(src)
    # Kurz-Story: die ersten Sekunden nach einer kleinen Anlaufzeit; Reel: längerer Ausschnitt
    s_len = min(15.0, total)
    s_start = min(1.0, max(total - s_len, 0))
    clip(src, os.path.join(outdir, f"{base}_story.mp4"), s_start, s_len)
    r_len = min(30.0, total)
    clip(src, os.path.join(outdir, f"{base}_reel.mp4"), 0, r_len)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("outdir")
    ap.add_argument("--name")
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    base = a.name or os.path.splitext(os.path.basename(a.src))[0]
    ext = os.path.splitext(a.src)[1].lower()
    if ext in IMG_EXT:
        photo(a.src, os.path.join(a.outdir, f"{base}.jpg"))
    elif ext in VID_EXT:
        video(a.src, a.outdir, base)
    else:
        sys.exit(f"Unbekanntes Format: {ext}")
    print("fertig:", base)


if __name__ == "__main__":
    main()
