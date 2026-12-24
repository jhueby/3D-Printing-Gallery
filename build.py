"""Turn sliced files into small viewable models + a catalogue.  python build.py [--force] [--only TEXT]"""
import argparse, gzip, hashlib, json, os, re, struct, sys, time, zipfile
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parent
DATA = Path(os.environ.get("GALLERY_DATA", HERE / "data"))
sys.path.insert(0, str(HERE))
import solid
import designs as D
ROOT = D.ROOT
LIMIT, VERSION = 160_000, 6            # triangles per model sent to the browser; bump VERSION to rebuild everything
NUM = rb'"([^"]+)"'


def mat(s):
    m = np.eye(4)
    if s:
        m[:, :3] = np.array(s.split(), float).reshape(4, 3)
    return m


def meshes(raw):
    """{object id: (V, F)} of one .model file; plain byte search, because some have a million triangles."""
    out = {}
    for m in re.finditer(rb'<object id="(\d+)"[^>]*>(.*?)</object>', raw, re.S):
        v = re.findall(rb"<vertex x=" + NUM + rb" y=" + NUM + rb" z=" + NUM, m[2])
        f = re.findall(rb"<triangle v1=" + NUM + rb" v2=" + NUM + rb" v3=" + NUM, m[2])
        if f:
            out[m[1].decode()] = (np.array(v, dtype=float), np.array(f, dtype=np.int64))
    return out


def read_3mf(path):
    """-> objects [{name, parts:[(V,F,neg,colour,partname)]}], facts"""
    z = zipfile.ZipFile(path)
    names = set(z.namelist())
    ns = {"m": "http://schemas.microsoft.com/3dmanufacturing/core/2015/02", "p": "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"}
    P = "{%s}" % ns["p"]
    main = ET.fromstring(re.sub(rb"<mesh>.*?</mesh>", b"", z.read("3D/3dmodel.model"), flags=re.S))
    cfg = json.loads(z.read("Metadata/project_settings.config")) if "Metadata/project_settings.config" in names else {}
    colours = cfg.get("filament_colour") or ["#808080"]
    info, conf = {}, {}
    if "Metadata/model_settings.config" in names:
        for o in ET.fromstring(z.read("Metadata/model_settings.config")).findall("object"):
            g = lambda e, k, dflt=None: next((m.get("value") for m in e.findall("metadata") if m.get("key") == k), dflt)
            conf[o.get("id")] = dict(name=g(o, "name", "part"), parts={p.get("id"): (p.get("subtype"), g(p, "name", ""), g(p, "extruder") or g(o, "extruder") or "1") for p in o.findall("part")})
    if "Metadata/slice_info.config" in names:
        pl = ET.fromstring(z.read("Metadata/slice_info.config")).find("plate")
        if pl is not None:
            m = {x.get("key"): x.get("value") for x in pl.findall("metadata")}
            info = dict(seconds=int(float(m.get("prediction") or 0)), grams=round(float(m.get("weight") or 0), 1), supports=m.get("support_used") == "true",
                        filaments=[dict(type=f.get("type"), color=f.get("color"), grams=float(f.get("used_g") or 0)) for f in pl.findall("filament")])
            for f in pl.findall("filament"):
                i = int(f.get("id")) - 1
                if i < len(colours) and f.get("color"):
                    colours[i] = f.get("color")
    cache, objs = {}, []
    res = {o.get("id"): o for o in main.find("m:resources", ns).findall("m:object", ns)}
    for item in main.find("m:build", ns).findall("m:item", ns):
        if item.get("printable") == "0":
            continue
        oid, M = item.get("objectid"), mat(item.get("transform"))
        c, parts = conf.get(oid, dict(name="part", parts={})), []
        for comp in res[oid].findall("m:components/m:component", ns):
            f = (comp.get(P + "path") or "/3D/3dmodel.model").lstrip("/")
            if f not in cache:
                cache[f] = meshes(z.read(f))
            got = cache[f].get(comp.get("objectid"))
            kind, pname, ext = c["parts"].get(comp.get("objectid"), ("normal_part", "", "1"))
            if got is None or kind not in ("normal_part", "negative_part"):
                continue
            T = mat(comp.get("transform")) @ M
            V = np.c_[got[0], np.ones(len(got[0]))] @ T
            e = min(max(int(ext) - 1, 0), len(colours) - 1)
            parts.append((V[:, :3], got[1], kind == "negative_part", colours[e][:7], pname))
        if not parts and res[oid].find("m:components", ns) is None:      # a plain 3MF: the mesh sits in the object itself
            if "" not in cache:
                cache[""] = meshes(z.read("3D/3dmodel.model"))
            if oid in cache[""]:
                V, F = cache[""][oid]
                parts.append(((np.c_[V, np.ones(len(V))] @ M)[:, :3], F, False, colours[0][:7], ""))
                c = dict(name=res[oid].get("name") or c["name"])
        if parts:
            objs.append(dict(name=c["name"], parts=parts))
    return objs, info


def read_stl(path):
    b = path.read_bytes()
    n = struct.unpack("<I", b[80:84])[0]
    if len(b) != 84 + 50 * n:
        v = np.array(re.findall(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)", b), dtype=float)
    else:
        v = np.frombuffer(b[84:], dtype=np.dtype([("n", "<3f4"), ("v", "<9f4"), ("c", "<u2")]))["v"].reshape(-1, 3).astype(float)
    return [dict(name=path.stem, parts=[(v, np.arange(len(v)).reshape(-1, 3), False, "#ffffff", "")])], {}


def convert(job):
    """One source file -> data/mesh/<id>.bin (gzip) + facts."""
    fid, src, pick, dst = job
    t0, path = time.time(), Path(src)
    try:
        objs, info = read_stl(path) if path.suffix.lower() == ".stl" else read_3mf(path)
        if pick:
            objs = [o for o in objs if re.search(pick, o["name"], re.I)]
        if not objs:
            return fid, dict(error="no matching objects")
        total = sum(len(p[1]) for o in objs for p in o["parts"])
        items, warn = [], []
        for o in objs:
            by, small = {}, sum(len(p[1]) for p in o["parts"]) < 260_000
            cols = {p[3] for p in o["parts"] if not p[2]}
            cutouts = any(p[2] for p in o["parts"])
            if small and (cutouts or (len(cols) == 1 and len(o["parts"]) > 1)) and len(cols) == 1:
                by[cols.pop()] = solid.surface([p[:3] for p in o["parts"]])
            else:
                for V, F, neg, col, _ in o["parts"]:
                    if not neg:
                        by.setdefault(col, []).append(V[F])
                by = {c: np.concatenate(t) for c, t in by.items()}
                if cutouts:
                    warn.append(f"{o['name']}: holes not cut")
            for col, T in by.items():
                items.append([o["name"], col, solid.simplify(T, max(4000, int(LIMIT * len(T) / max(total, LIMIT))))])
        lo = np.min([T.reshape(-1, 3).min(0) for *_, T in items], 0)
        hi = np.max([T.reshape(-1, 3).max(0) for *_, T in items], 0)
        scale = float((hi - lo).max()) / 65535
        pos, nor, idx, head, base, first, vol = [], [], [], [], 0, 0, 0.0
        for name, col, T in items:
            q = np.zeros((len(T) * 3, 4), np.uint16)
            q[:, :3] = np.round((T.reshape(-1, 3) - lo) / scale)
            nn = np.zeros((len(q), 4), np.int8)
            nn[:, :3] = np.round(solid.normals(T) * 127)
            rec = np.c_[q.view(np.uint8).reshape(-1, 8), nn.view(np.uint8).reshape(-1, 4)]
            u, inv = np.unique(np.ascontiguousarray(rec).view("V12").reshape(-1), return_inverse=True)
            u = u.view(np.uint8).reshape(-1, 12)
            pos.append(u[:, :8]); nor.append(u[:, 8:]); idx.append((inv.reshape(-1) + base).astype(np.uint32))
            P = T.reshape(-1, 3)
            head.append(dict(name=name, color=col, first=first, count=len(P), lo=[round(float(x), 2) for x in P.min(0)], hi=[round(float(x), 2) for x in P.max(0)]))
            base += len(u); first += len(P); vol += solid.volume(T)
        h = json.dumps(dict(lo=lo.tolist(), hi=hi.tolist(), scale=scale, verts=base, indices=first, items=head)).encode()
        h += b" " * (-(len(h) + 4) % 4)
        blob = struct.pack("<I", len(h)) + h + np.concatenate(pos).tobytes() + np.concatenate(nor).tobytes() + np.concatenate(idx).tobytes()
        out = Path(dst)
        tmp = out.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_bytes(gzip.compress(blob, 6))
        tmp.replace(out)
        return fid, dict(info, size=[round(float(x), 1) for x in hi - lo], tris=first // 3, volume_cm3=round(vol / 1000, 1), objects=[x["name"] for x in head],
                         colors=sorted({x["color"] for x in head}), kb=out.stat().st_size // 1024, took=round(time.time() - t0, 1), warn=warn)
    except Exception as e:  # noqa: BLE001 - one bad file must not stop the gallery
        return fid, dict(error=f"{type(e).__name__}: {e}")


def fid_of(ref):
    return hashlib.sha1(ref.encode()).hexdigest()[:12]


def plan():
    """designs + anything sliced that nobody listed."""
    designs = json.loads(json.dumps(D.DESIGNS))
    listed = {f.split("#")[0] for d in designs for p in d["pieces"] for f in p["files"]}
    extra = []
    for p in {p for pattern in D.LOOK_FOR for p in ROOT.glob(pattern)}:
        rel = p.relative_to(ROOT).as_posix()
        if rel not in listed and not any(x in rel for x in D.IGNORE):
            extra.append((p.stat().st_mtime, rel))
    for _, rel in sorted(extra, reverse=True):
        stem = re.sub(r"(\.gcode)?\.(3mf|stl)$", "", Path(rel).name, flags=re.I)
        designs.insert(0, dict(id="new-" + fid_of(rel), title=re.sub(r"[_+]+", " ", stem).strip(), group="New", blurb="Found in your files and not sorted into a group yet.", pieces=[dict(name="Plate", want=1, files=[rel])]))
    return designs


def save(cat, designs, files):
    tmp = cat.with_suffix(".tmp")
    tmp.write_text(json.dumps(dict(designs=[d for d in designs if any(p["files"] for p in d["pieces"])], files=files), indent=1), "utf-8")
    tmp.replace(cat)


def build(force=False, only="", workers=4, say=print):
    (DATA / "mesh").mkdir(parents=True, exist_ok=True)
    cat = DATA / "catalog.json"
    old = json.loads(cat.read_text("utf-8"))["files"] if cat.exists() else {}
    designs, files, jobs = plan(), {}, []
    for d in designs:
        for p in d["pieces"]:
            ids = []
            for ref in p["files"]:
                path, _, pick = ref.partition("#")
                src = ROOT / path
                if not src.exists():
                    say("missing:", path)
                    continue
                fid, st = fid_of(ref), src.stat()
                stamp = f"{VERSION}-{int(st.st_mtime)}-{st.st_size}"
                ids.append(fid)
                files[fid] = dict(path=path, name=src.name, made=int(st.st_mtime), stamp=stamp)
                o = old.get(fid, {})
                if not force and not (only and only in path) and o.get("stamp") == stamp and not o.get("error") and (DATA / "mesh" / f"{fid}.bin").exists():
                    files[fid] = dict(o, **files[fid])
                elif all(j[0] != fid for j in jobs):
                    jobs.append((fid, str(src), pick, str(DATA / "mesh" / f"{fid}.bin")))
            p["files"] = ids
    if jobs:
        jobs.sort(key=lambda j: os.path.getsize(j[1]))
        with ProcessPoolExecutor(min(workers, len(jobs))) as ex:
            for fut in as_completed([ex.submit(convert, j) for j in jobs]):
                fid, r = fut.result()
                files[fid].update(r)
                (DATA / "thumb" / f"{fid}.webp").unlink(missing_ok=True)   # the browser draws a fresh picture
                save(cat, designs, files)                # each model counts as soon as it is ready
                say(flush=True, *[f"{r.get('took', '-')}s {r.get('tris', '')} tris {r.get('kb', '')} KB {files[fid]['name']} {r.get('error') or ''} {r.get('warn') or ''}"])
    save(cat, designs, files)
    return len(jobs)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    t = time.time()
    print(build(a.force, a.only, workers=6), "converted in", round(time.time() - t), "s")
