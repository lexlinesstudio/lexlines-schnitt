#!/usr/bin/env python3
"""Website lexlines.de veröffentlichen: gebaute Dateien (dist/) mit dem Server vergleichen und nur Geändertes hochladen.
Anmeldung per GitHub-OIDC (kein Passwort). Aufruf: python3 deploy_site.py <dist-Ordner>"""
import hashlib
import json
import os
import sys
import time
import urllib.request

API = "https://app.lexlines.de/api/site.php"
CHUNK = 6 * 1024 * 1024
_T = {"t": "", "at": 0.0}


def oidc():
    if not _T["t"] or time.time() - _T["at"] > 240:
        req = urllib.request.Request(os.environ["ACTIONS_ID_TOKEN_REQUEST_URL"] + "&audience=lexlines-content",
                                     headers={"Authorization": "Bearer " + os.environ["ACTIONS_ID_TOKEN_REQUEST_TOKEN"]})
        with urllib.request.urlopen(req, timeout=30) as r:
            _T["t"], _T["at"] = json.loads(r.read())["value"], time.time()
    return _T["t"]


def call(query, data=None, headers=None, tries=6):
    for n in range(tries):
        try:
            req = urllib.request.Request(f"{API}?{query}", data=data,
                                         headers={"X-GitHub-OIDC": oidc(), "User-Agent": "LexLines-Site/1.0", **(headers or {})})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            if n == tries - 1:
                raise
            print(f"  Server antwortet nicht ({e}), neuer Versuch")
            time.sleep(10 * (n + 1))


def multipart(fields, blob):
    b = "----ll" + os.urandom(8).hex()
    out = bytearray()
    for k, v in fields.items():
        out += f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
    out += f'--{b}\r\nContent-Disposition: form-data; name="f"; filename="x"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
    out += blob + f"\r\n--{b}--\r\n".encode()
    return bytes(out), b


def main(dist):
    files = []
    for base, _dirs, names in os.walk(dist):
        for n in names:
            full = os.path.join(base, n)
            rel = os.path.relpath(full, dist).replace(os.sep, "/")
            with open(full, "rb") as f:
                head = f.read(200)
            if head.startswith(b"version https://git-lfs"):
                continue          # Medien-Platzhalter – echte Datei liegt schon auf dem Server
            if rel.endswith(".php") or rel.lower().endswith(".zip"):
                continue
            files.append(rel)
    print(f"Gebaut: {len(files)} Dateien")
    diff = []
    for k in range(0, len(files), 300):
        batch = files[k:k + 300]
        items = [{"p": p, "h": hashlib.md5(open(os.path.join(dist, p), "rb").read()).hexdigest()} for p in batch]
        res = json.loads(call("check=1", json.dumps(items).encode(), {"Content-Type": "application/json"}))
        diff += res["diff"]
    print(f"Geändert: {len(diff)} Dateien")
    for i, p in enumerate(diff, 1):
        data = open(os.path.join(dist, p), "rb").read()
        total = len(data)
        for off in range(0, max(total, 1), CHUNK):
            body, b = multipart({"p": p, "off": off, "total": total}, data[off:off + CHUNK])
            call("put=1", body, {"Content-Type": f"multipart/form-data; boundary={b}"})
        if i % 50 == 0 or i == len(diff):
            print(f"  hochgeladen {i}/{len(diff)}")
    print("FERTIG")


if __name__ == "__main__":
    main(sys.argv[1])
