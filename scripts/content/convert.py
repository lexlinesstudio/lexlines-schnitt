#!/usr/bin/env python3
"""Wandelt Content-Videos, die auf dem Handy nicht sauber laufen (iPhone-Originale .mov/HEVC, sehr große Dateien),
in handytaugliches MP4 um (H.264, max. 1080 breit, schneller Start) und legt sie samt Vorschaubild wieder ab.
Keine Dateien, Bilder oder Kundendaten ins Log oder Repo – nur IDs und Größen."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import daily  # noqa: E402  (api_request, multipart, poster, API)


def main():
    data = json.loads(daily.api_request(f"{daily.API}?requests=1"))
    todo = data.get("convert") or []
    print(f"Umwandeln: {len(todo)} Video(s)")
    for item in todo:
        cid = item["id"]
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "src")
            dst = os.path.join(tmp, f"c{cid}.mp4")
            with open(src, "wb") as f:
                f.write(daily.api_request(f"{daily.API}?getc={cid}"))
            vf = "scale='min(1080,iw)':-2:flags=lanczos,format=yuv420p"
            cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", src, "-map", "0:v:0", "-map", "0:a:0?", "-vf", vf,
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-maxrate", "8M", "-bufsize", "16M",
                   "-profile:v", "high", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", dst]
            try:
                subprocess.run(cmd, check=True, timeout=900)
            except Exception as e:
                print(f"#{cid}: Umwandlung fehlgeschlagen ({type(e).__name__})")
                continue
            t = daily.poster(dst)
            body, boundary = daily.multipart({}, dst, "c", os.path.basename(dst), extra={"t": t} if t else None)
            res = json.loads(daily.api_request(f"{daily.API}?replace={cid}", data=body,
                                               headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}))
            print(f"#{cid}: {item['size'] // 1048576} MB {item['mime']} -> {os.path.getsize(dst) // 1048576} MB mp4", res)


if __name__ == "__main__":
    main()
