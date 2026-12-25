"""Print gallery web server (stdlib only).  python server.py  ->  http://127.0.0.1:8101

Reads the printer, never commands it. Only this PC can open it unless GALLERY_BIND and GALLERY_HOSTS say otherwise.
"""
import json
import mimetypes
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import access  # noqa: E402
import history as H  # noqa: E402

PORT = int(os.environ.get("GALLERY_PORT", "8101"))
BIND = os.environ.get("GALLERY_BIND", "127.0.0.1")
HOSTS = {h.strip().lower() for h in os.environ.get("GALLERY_HOSTS", f"localhost:{PORT},127.0.0.1:{PORT}").split(",")}
STATIC, DATA = HERE / "static", H.DATA
CSP = "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob: data:; connect-src 'self'; manifest-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
FID = re.compile(r"^[0-9a-f]{12}$")


def picture(b):
    """Type of a saved picture. Safari can only make PNG, so both are kept under the same name."""
    return "image/webp" if b[:4] == b"RIFF" and b[8:12] == b"WEBP" else "image/png" if b[:8] == b"\x89PNG\r\n\x1a\n" else None


class App:
    def __init__(self):
        self.rev, self.building, self.cat, self.cat_m = int(time.time()), False, None, 0
        self.tracker = H.Tracker(self.bump)

    def bump(self):
        self.rev += 1

    def catalog(self):
        p = DATA / "catalog.json"
        m = p.stat().st_mtime if p.exists() else 0
        if m != self.cat_m or self.cat is None:
            self.cat = json.loads(p.read_text("utf-8")) if m else dict(designs=[], files={})
            self.cat_m = m
            self.bump()
        return self.cat

    def scan(self):
        """Pick up newly sliced files on its own."""
        import build
        while True:
            try:
                self.building = True
                if build.build(workers=2, say=lambda *a, **k: None):
                    self.bump()
            except Exception as e:  # noqa: BLE001
                print("scan failed:", type(e).__name__, e, file=sys.stderr, flush=True)
            self.building = False
            time.sleep(60)

    def state(self):
        cat = self.catalog()
        st, rs = H.status(cat)
        marks = H.load("marks.json", {})
        files = {}
        for i, f in cat["files"].items():
            thumb = DATA / "thumb" / f"{i}.webp"
            files[i] = dict({k: f.get(k) for k in ("name", "path", "made", "seconds", "grams", "filaments", "size", "tris", "objects", "colors", "supports", "kb", "error")},
                            v=f["stamp"].replace("-", ""), thumb=int(thumb.stat().st_mtime) if thumb.exists() else 0, st=st[i])
        notes = marks.get("_designs", {})
        return dict(rev=self.rev, designs=[dict(d, mine=notes.get(d["id"], {})) for d in cat["designs"]], files=files,
                    runs=[{k: r.get(k) for k in ("name", "start", "end", "result", "source", "said", "note", "day_only", "seen_late", "files")} for r in rs], live=self.live())

    def live(self):
        t = self.tracker
        live = dict(t.live or {}, problem=t.error, rev=self.rev, building=self.building)
        if live.get("file"):
            k = H.key(live["file"])
            c = [(f["made"], i) for i, f in self.catalog()["files"].items() if H.key(f["name"]) == k]
            live["fid"] = max(c)[1] if c else None
        return live


APP = App()


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "gallery", "", "HTTP/1.1"
    timeout = 30

    def log_message(self, *a):
        pass

    def reply(self, code, body=b"", ctype="application/json; charset=utf-8", **headers):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in {"Content-Security-Policy": CSP, "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                     "Cross-Origin-Resource-Policy": "same-origin", "Cache-Control": "no-store", **{k.replace("_", "-"): v for k, v in headers.items()}}.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def js(self, obj, code=200):
        self.reply(code, json.dumps(obj, ensure_ascii=False).encode())

    def allowed(self):
        """Refuse other host names (a web page could reach this server through a look-alike address) and, if set up, anyone not signed in."""
        why = "unknown host" if (self.headers.get("Host") or "").lower() not in HOSTS else access.refuse(self.headers) if access.ON else None
        if why:
            self.js(dict(error=why), 403)
        return not why

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/healthz":
            return self.js(dict(ok=True))
        if not self.allowed():
            return
        if path == "/api/state":
            return self.js(APP.state())
        if path == "/api/live":
            return self.js(APP.live())
        if m := re.match(r"^/(mesh|thumb)/([0-9a-f]{12})$", path):
            f = DATA / m[1] / (m[2] + (".bin" if m[1] == "mesh" else ".webp"))
            if not f.exists():
                return self.js(dict(error="not ready"), 404)
            extra = dict(Content_Encoding="gzip") if m[1] == "mesh" else {}
            data = f.read_bytes()
            return self.reply(200, data, "application/octet-stream" if m[1] == "mesh" else picture(data) or "image/webp", Cache_Control="private, max-age=31536000, immutable", **extra)
        name = "index.html" if path == "/" else path.lstrip("/")
        f = (STATIC / name).resolve()
        if f.parent != STATIC.resolve() or not f.is_file():
            return self.js(dict(error="not found"), 404)
        self.reply(200, f.read_bytes(), (mimetypes.guess_type(f.name)[0] or "application/octet-stream").replace("text/javascript", "text/javascript; charset=utf-8"), Cache_Control="no-cache")

    do_HEAD = do_GET

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        limit = 900_000 if self.path.startswith("/thumb/") else 4000
        if n > limit:
            self.close_connection = True
            return self.js(dict(error="too large"), 413)
        body = self.rfile.read(n)
        # a custom header can't be sent from another site without a pre-flight, which this server never grants
        origin = (self.headers.get("Origin") or "").split("//")[-1].lower()
        if not self.allowed():
            return
        if self.headers.get("X-Gallery") != "1" or (origin and origin not in HOSTS):
            return self.js(dict(error="refused"), 403)
        files = APP.catalog()["files"]
        if m := re.match(r"^/thumb/([0-9a-f]{12})$", self.path):
            if m[1] not in files or not picture(body):
                return self.js(dict(error="not a picture of a known model"), 400)
            (DATA / "thumb").mkdir(parents=True, exist_ok=True)
            (DATA / "thumb" / f"{m[1]}.webp").write_bytes(body)
            return self.js(dict(ok=True))
        try:
            q = json.loads(body)
            assert isinstance(q, dict)
        except Exception:  # noqa: BLE001
            return self.js(dict(error="bad request"), 400)
        with H.LOCK:
            marks = H.load("marks.json", {})
            if self.path == "/api/mark" and FID.match(str(q.get("file"))) and q["file"] in files:
                path, count = files[q["file"]]["path"], q.get("printed")
                if count is None:
                    marks.pop(path, None)                # back to what the printer says
                elif isinstance(count, int) and 0 <= count <= 999:
                    marks[path] = dict(printed=count, at=time.time())
                else:
                    return self.js(dict(error="count must be 0 to 999"), 400)
            elif self.path == "/api/design" and any(d["id"] == q.get("id") for d in APP.catalog()["designs"]):
                m = marks.setdefault("_designs", {}).setdefault(q["id"], {})
                if "note" in q:
                    m["note"] = str(q["note"])[:2000]
                if q.get("plan") in ("", "next", "retired"):
                    m["plan"] = q["plan"]
            else:
                return self.js(dict(error="not found"), 404)
            H.store("marks.json", marks)
        APP.bump()
        self.js(APP.state())


if __name__ == "__main__":
    mimetypes.add_type("text/javascript", ".js")
    mimetypes.add_type("application/manifest+json", ".webmanifest")
    if "--no-printer" not in sys.argv:
        APP.tracker.start()
    if "--no-scan" not in sys.argv:
        threading.Thread(target=APP.scan, daemon=True).start()
    print(f"Print gallery on http://{BIND}:{PORT}", flush=True)
    ThreadingHTTPServer((BIND, PORT), Handler).serve_forever()
