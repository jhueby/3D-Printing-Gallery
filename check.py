"""Independent check of the cut-outs: compare each skin's volume with random-point sampling of the original solids.
  python check.py [TEXT] [--seconds 50] [--part i/n]"""
import argparse, re, sys, time, json
import numpy as np
import build, solid
ap = argparse.ArgumentParser(); ap.add_argument("text", nargs="?", default=""); ap.add_argument("--seconds", type=float, default=50); ap.add_argument("--part", default="0/1"); ap.add_argument("--skip", default="")
a = ap.parse_args(); i, n = map(int, a.part.split("/")); t0 = time.time(); bad = done = 0
class Ray(solid.Solid):                       # ray counting only: never uses the shortcut for convex solids
    def __init__(s, *p):
        super().__init__(*p)
        q, _ = np.linalg.qr(np.array([[.31, .87, .12], [.77, -.21, .45], [.53, .11, -.83]])); s.R = q; s.RT = s.T @ q.T; s.convex = False
cat = json.loads((build.DATA / "catalog.json").read_text("utf-8")); seen = set()
for f in sorted((x for x in cat["files"].values() if x["path"].endswith("3mf") and a.text in x["path"] and x.get("tris")), key=lambda x: x["name"])[i::n]:
    if f["path"] in seen or (a.skip and re.search(a.skip, f["path"])) or time.time() - t0 > a.seconds: continue
    seen.add(f["path"])
    for o in build.read_3mf(build.ROOT / f["path"])[0]:
        tri = sum(len(p[1]) for p in o["parts"])
        if not any(p[2] for p in o["parts"]) or tri > 20000: continue
        S = [Ray(*p[:3]) for p in o["parts"]]
        lo, hi = np.min([s.lo for s in S if not s.neg], 0), np.max([s.hi for s in S if not s.neg], 0); N = 15000
        p = np.random.default_rng(1).uniform(lo, hi, (N, 3)); sol = np.zeros(N, bool); hole = np.zeros(N, bool)
        for s in S:
            if s.neg: hole |= s.inside(p)
            else: sol |= s.inside(p)
        k = (sol & ~hole).mean(); box = np.prod(hi - lo) / 1000; want, err = k * box, 4 * box * (k * (1 - k) / N) ** .5
        T = solid.surface([x[:3] for x in o["parts"]]); got = solid.volume(T) / 1000
        leak = np.abs(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]).sum(0)).max() / 2
        ok = abs(got - want) < err + .003 * want and leak < 1; bad += not ok; done += 1
        print("ok  " if ok else "BAD ", f["name"][:44], o["name"][:24], f"skin {got:.1f} cm3, sampled {want:.1f} +-{err:.1f}, gap {leak:.2f} mm2", flush=True)
print(f"part {a.part}: {done} checked, {bad} bad, {time.time() - t0:.0f} s")
