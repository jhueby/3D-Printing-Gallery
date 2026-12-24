"""What has been printed. Merges four sources, newest knowledge wins:

  live   the printer itself, over its local connection (one record per job number)   data/runs.json
  more   any other record of past prints                                            designs.more_runs()
  seed   prints from before the tracker existed                                     designs.SEED
  marks  what you ticked by hand                                                    data/marks.json
"""
import json
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path

import designs as D

HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("GALLERY_DATA", HERE / "data"))
LOCK = threading.RLock()
BUSY = {"RUNNING", "PREPARE", "PAUSE", "SLICING"}


def key(name):
    """'Foo.gcode.3mf', 'Foo.gcode' and 'foo ' are the same print."""
    return re.sub(r"(\.gcode)?(\.3mf)?$", "", (name or "").strip(), flags=re.I).strip().lower()


def load(name, default):
    try:
        return json.loads((DATA / name).read_text("utf-8"))
    except FileNotFoundError:
        return default


def store(name, obj):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATA / (name + ".tmp")
    tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False), "utf-8")
    tmp.replace(DATA / name)


def from_seed():
    out = []
    for name, when, result, source, note in D.SEED:
        exact = len(when) > 10
        t = datetime.strptime(when, "%Y-%m-%d %H:%M" if exact else "%Y-%m-%d").timestamp() + (0 if exact else 43200)
        out.append(dict(name=name, start=None, end=t, result=result, source="seed", said=source, note=note, day_only=not exact))
    return out


def runs():
    """Every print once, newest first."""
    out = []
    for r in load("runs.json", []) + D.more_runs() + from_seed():
        end = r.get("end") or time.time()
        for o in out:
            if key(o["name"]) != key(r["name"]):
                continue
            oe = o.get("end") or time.time()
            near = abs(oe - end) < 1200
            inside = r.get("start") and o.get("start") and r["start"] < oe - 60 and o["start"] < end - 60
            if near or inside:
                if r["source"] != "seed" and r.get("start") and (not o.get("start") or r["start"] < o["start"]):
                    o["start"] = r["start"]
                o["note"] = o.get("note") or r.get("note", "")
                break
        else:
            out.append(dict(r))
    return sorted(out, key=lambda r: -(r.get("end") or 9e12))


def status(catalog):
    """-> {file id: {...}} for every file, plus the run list with file ids attached."""
    files, marks = catalog["files"], load("marks.json", {})
    by = {}
    for fid, f in files.items():
        by.setdefault(key(f["name"]), []).append(fid)
    st = {fid: dict(printed=0, failed=0, last=None, state="none") for fid in files}
    alias = [(a.lower(), [x for p in d["pieces"] for x in p["files"]]) for d in catalog["designs"] for a in d.get("alias", [])]
    rs = runs()
    for r in rs:
        ids = by.get(key(r["name"])) or next((x for a, x in alias if key(r["name"]).startswith(a)), [])
        if ids:
            when = r.get("start") or r.get("end") or time.time()
            paths = sorted({files[i]["path"] for i in ids}, key=lambda p: next(files[i]["made"] for i in ids if files[i]["path"] == p))
            older = [p for p in paths if next(files[i]["made"] for i in ids if files[i]["path"] == p) <= when]
            path = (older or paths)[-1 if older else 0]  # same file name used twice: take the newest one that existed then
            r["files"] = [i for i in ids if files[i]["path"] == path]
        for i in r.get("files", []):
            s = st[i]
            if r["result"] == "printed":
                s["printed"] += 1
            elif r["result"] == "failed":
                s["failed"] += 1
            if not s["last"] or (r.get("end") or 9e12) > s["last"]:
                s["last"] = r.get("end")
                s["day_only"] = bool(r.get("day_only"))
                s["note"] = r.get("note", "")
            if r["result"] == "printing":
                s["state"] = "printing"
    unsure = {key(n) for n in D.UNSURE}
    for i, s in st.items():
        m = marks.get(files[i]["path"], {})
        if m.get("printed") is not None:
            # a hand count replaces everything up to the moment it was made; later prints still add to it
            later = [r for r in rs if i in r.get("files", []) and r["result"] == "printed" and (r.get("end") or 0) > m["at"]]
            s.update(printed=m["printed"] + len(later), by_hand=True)
            s["last"] = (later[0]["end"] if later else m["at"] if m["printed"] else None)
        if s["state"] != "printing":
            s["state"] = ("printed" if s["printed"] else "unsure" if key(files[i]["name"]) in unsure and "printed" not in m
                          else "failed" if s["failed"] and "printed" not in m else "none")
    return st, rs


class Tracker(threading.Thread):
    """Listens to the printer and writes one record per job. Read-only: it never sends the printer a command."""

    def __init__(self, on_change):
        super().__init__(daemon=True, name="tracker")
        self.live, self.error, self.on_change = None, "Connecting to the printer", on_change

    def run(self):
        import printer
        while True:
            try:
                c = printer.load_env(D.ENV)
                if not all(c.get(k) for k in ("BAMBU_HOST", "BAMBU_SERIAL", "BAMBU_ACCESS_CODE")):
                    self.error = "No printer set up"
                    return
                DATA.mkdir(parents=True, exist_ok=True)
                p = printer.Printer(c["BAMBU_HOST"], c["BAMBU_SERIAL"], c["BAMBU_ACCESS_CODE"], DATA / "cert_pins.json")
                p.start()
                while True:
                    self.tick(p)
                    time.sleep(4)
            except Exception as e:  # noqa: BLE001
                self.error = f"Printer connection failed ({type(e).__name__})"
                time.sleep(30)

    def tick(self, p):
        if not p.connected.is_set() or not p.got_status.is_set():
            self.live, self.error = None, "The printer is off or not reachable"
            return
        s = p.summary()
        self.error = None
        self.live = dict(state=s.get("state"), stage=s.get("stage"), file=s.get("file"), pct=s.get("progress_pct"), left_min=s.get("remaining_min"), layer=s.get("layer"),
                         nozzle=s.get("nozzle_c"), bed=s.get("bed_c"), error=s.get("print_error"), at=time.time(), ams=s["trays"])
        self.record(s["job"], s)

    def record(self, job, s):
        st, name = s.get("state"), s.get("file")
        if not name or st not in BUSY | {"FINISH", "FAILED"} or job in ("", "0"):
            return
        with LOCK:
            rs = load("runs.json", [])
            r = next((x for x in rs if x["job"] == job), None)
            now, before = time.time(), json.dumps(r)
            if r is None:
                if st in ("FINISH", "FAILED"):
                    # finished before we were watching: only keep it if nobody else has it
                    if any(key(x["name"]) == key(name) and now - (x.get("end") or now) < 4 * 86400 for x in D.more_runs() + from_seed()):
                        return
                    r = dict(job=job, name=name, start=None, end=now, seen_late=True, source="live")
                else:
                    r = dict(job=job, name=name, start=now, end=None, result="printing", source="live", seen_late=(s.get("progress_pct") or 0) > 3)
                rs.append(r)
            if st in BUSY:
                r.update(result="printing", end=None)
            elif r.get("result") != {"FINISH": "printed", "FAILED": "failed"}[st]:
                r.update(result="printed" if st == "FINISH" else "failed", end=now)
                r["layers"] = s.get("layer")
            for old in rs:                               # a job that vanished without a result
                if old["job"] != job and old["result"] == "printing":
                    old.update(result="unknown", end=now)
            if json.dumps(r) != before:
                store("runs.json", rs)
                self.on_change()
