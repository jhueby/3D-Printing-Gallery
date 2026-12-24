"""Exact-enough mesh booleans for the gallery (numpy only).

The slicer files keep each design as many overlapping solids plus "negative" solids (holes). A viewer that just draws
them shows the holes as solid lumps. `surface(parts)` returns only the real outer skin of (union of solids) minus
(union of negatives): every triangle is split where another solid's surface crosses it, then a piece is kept only if
one side of it is plastic and the other side is air.
"""
import numpy as np

EPS = 1e-3          # mm, how far to step off a face when asking "plastic or air?"
TOL = 1e-4         # mm; slicer files round coordinates, so faces that "touch" can differ by a few 1e-6


class Solid:
    def __init__(self, V, F, neg):
        self.T = V[F].astype(float)                      # (n,3,3)
        n = np.cross(self.T[:, 1] - self.T[:, 0], self.T[:, 2] - self.T[:, 0])
        L = np.linalg.norm(n, axis=1)
        ok = L > 1e-10
        self.T, n, L = self.T[ok], n[ok], L[ok]
        self.N = n / L[:, None]
        if len(self.T) and np.einsum("ij,ij->i", self.T[:, 0], np.cross(self.T[:, 1], self.T[:, 2])).sum() < 0:
            self.T, self.N = self.T[:, ::-1], -self.N    # inside-out mesh: turn it the right way round
        self.neg = neg
        self.lo, self.hi = self.T.min((0, 1)), self.T.max((0, 1))
        d = np.einsum("ij,ij->i", self.N, self.T[:, 0])
        big = np.linalg.norm(np.cross(self.T[:, 1] - self.T[:, 0], self.T[:, 2] - self.T[:, 0]), axis=1) > 1e-4
        _, i = np.unique(np.round(np.c_[self.N, d][big], 3), axis=0, return_index=True)
        P = np.c_[self.N, d][big][i]
        pts = np.unique(np.round(self.T.reshape(-1, 3), 5), axis=0)
        self.convex = 0 < len(P) <= 500 and all((pts @ P[i:i + 64, :3].T - P[i:i + 64, 3]).max() < 2e-3 for i in range(0, len(P), 64))
        self.planes = P if self.convex else None
        if not self.convex:
            q, _ = np.linalg.qr(np.array([[.31, .87, .12], [.77, -.21, .45], [.53, .11, -.83]]))
            self.R = q                                   # odd angle, so the test ray never runs along an edge
            self.RT = self.T @ q.T
            self.tlo, self.thi = self.T.min(1), self.T.max(1)

    def inside(self, p):
        out = np.zeros(len(p), bool)
        box = np.where(((p > self.lo - TOL) & (p < self.hi + TOL)).all(1))[0]
        if not len(box):
            return out
        if self.convex:
            q = p[box]
            r = np.ones(len(q), bool)
            for i in range(0, len(self.planes), 32):
                P = self.planes[i:i + 32]
                r &= ((q @ P[:, :3].T - P[:, 3]) < 0).all(1)
            out[box] = r
            return out
        q, T = p[box] @ self.R.T, self.RT
        a, b, c = T[:, 0], T[:, 1], T[:, 2]
        order = np.argsort(q[:, 0])
        q = q[order]
        r = np.zeros(len(q), bool)
        xlo, xhi, ylo, yhi = T[:, :, 0].min(1), T[:, :, 0].max(1), T[:, :, 1].min(1), T[:, :, 1].max(1)
        den = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
        for i in range(0, len(q), 256):                  # points sorted in x, so each batch only meets nearby triangles
            Q = q[i:i + 256]
            k = np.where((xhi >= Q[0, 0]) & (xlo <= Q[-1, 0]) & (yhi >= Q[:, 1].min()) & (ylo <= Q[:, 1].max()) & (np.abs(den) > 1e-14))[0]
            if not len(k):
                continue
            A, B, C, D = a[k], b[k], c[k], den[k]
            px, py = Q[:, None, 0] - A[:, 0], Q[:, None, 1] - A[:, 1]
            u = (px * (C[:, 1] - A[:, 1]) - py * (C[:, 0] - A[:, 0])) / D
            v = (py * (B[:, 0] - A[:, 0]) - px * (B[:, 1] - A[:, 1])) / D
            z = A[:, 2] + u * (B[:, 2] - A[:, 2]) + v * (C[:, 2] - A[:, 2])
            hit = (u >= 0) & (v >= 0) & (u + v <= 1) & (z > Q[:, None, 2])
            r[i:i + 256] = hit.sum(1) & 1
        res = np.zeros(len(q), bool)
        res[order] = r
        out[box] = res
        return out


def cut(poly, a, b, c):
    """Split a convex 2D polygon [(x,y)] by the line ax+by=c -> (part above, part below); either may be None."""
    s = [a * x + b * y - c for x, y in poly]
    if max(s) <= TOL:
        return None, poly
    if min(s) >= -TOL:
        return poly, None
    up, dn = [], []
    k = len(poly)
    for i in range(k):
        p, si, j = poly[i], s[i], (i + 1) % k
        sj = s[j]
        if si >= -TOL:
            up.append(p)
        if si <= TOL:
            dn.append(p)
        if (si > TOL and sj < -TOL) or (si < -TOL and sj > TOL):
            t, q = si / (si - sj), poly[j]
            x = (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
            up.append(x)
            dn.append(x)
    return (up if len(up) > 2 else None), (dn if len(dn) > 2 else None)


def split_convex(poly, B, o, uv, n):
    """Pieces of poly outside the convex solid B + the piece inside it. Unchanged if it never enters."""
    out, rest = [], poly
    P = B.planes
    for (a, b), c in zip((P[:, :3] @ uv.T).tolist(), (P[:, 3] - P[:, :3] @ o).tolist()):
        if abs(a) + abs(b) < 1e-7:                       # parallel to this face
            if c < -TOL:
                return [poly]
            continue
        up, rest = cut(rest, a, b, c)
        if up is not None:
            out.append(up)
        if rest is None:
            return [poly]
    return out + [rest] if out else [poly]


def crossings(T3, B, o, uv, n, k):
    """The lines where B's surface crosses this triangle, in the triangle's own 2D coordinates: rows (px,py,qx,qy)."""
    X = B.T[k] - o
    s = X @ n
    on = np.abs(s) <= TOL
    m = (s.min(1) <= TOL) & (s.max(1) >= -TOL) & ~on.all(1)     # faces lying in the plane: their neighbours do the cutting
    X, s, on = X[m], s[m], on[m]
    if not len(X):
        return []
    X = X @ uv.T
    pts, ok = np.zeros((len(X), 6, 2)), np.zeros((len(X), 6), bool)
    pts[:, :3], ok[:, :3] = X, on
    for i, (a, b) in enumerate(((0, 1), (1, 2), (2, 0))):
        c = ~on[:, a] & ~on[:, b] & ((s[:, a] > 0) != (s[:, b] > 0))
        t = np.where(c, s[:, a] / np.where(c, s[:, a] - s[:, b], 1), 0)[:, None]
        pts[:, 3 + i], ok[:, 3 + i] = X[:, a] + (X[:, b] - X[:, a]) * t, c
    two = ok.sum(1) == 2
    pts, ok = pts[two], ok[two]
    if not len(pts):
        return []
    seg = pts[ok].reshape(-1, 2, 2)
    # drop the ones that miss the triangle altogether
    f = (T3 - o) @ uv.T
    keep = np.ones(len(seg), bool)
    t0, t1 = np.zeros(len(seg)), np.ones(len(seg))
    for i in range(3):
        e = f[(i + 1) % 3] - f[i]
        L = np.hypot(*e)
        g = np.array([-e[1], e[0]]) / L
        a, b = (seg[:, 0] - f[i]) @ g, (seg[:, 1] - f[i]) @ g
        keep &= (a > 1e-5) | (b > 1e-5)
        d = np.where(np.abs(a - b) > 1e-15, a - b, 1)
        t0 = np.where((a < 0) & (b > 0), np.maximum(t0, a / d), t0)
        t1 = np.where((a > 0) & (b < 0), np.minimum(t1, a / d), t1)
    seg = seg[keep & (t1 - t0 > 1e-9)].reshape(-1, 4)
    flip = (seg[:, 0] > seg[:, 2]) | ((seg[:, 0] == seg[:, 2]) & (seg[:, 1] > seg[:, 3]))
    seg[flip] = seg[flip][:, [2, 3, 0, 1]]
    return np.unique(np.round(seg, 6), axis=0).tolist()


def pairs(A, k, B):
    """{triangle of A: triangles of B that may cross it}, tested in bulk."""
    out = {}
    db = np.einsum("ij,ij->i", B.N, B.T[:, 0])
    for i in range(0, len(k), 256):
        q = k[i:i + 256]
        t = A.T[q]
        lo, hi = t.min(1)[:, None] - TOL, t.max(1)[:, None] + TOL
        a, b = np.where(((B.tlo <= hi) & (B.thi >= lo)).all(2))
        if not len(a):
            continue
        s = np.einsum("nij,nj->ni", B.T[b], A.N[q[a]]) - np.einsum("ij,ij->i", A.N[q[a]], t[a, 0])[:, None]
        r = np.einsum("nij,nj->ni", t[a], B.N[b]) - db[b][:, None]
        m = (s.min(1) <= TOL) & (s.max(1) >= -TOL) & (r.min(1) <= TOL) & (r.max(1) >= -TOL)
        a, b = a[m], b[m]
        if len(a):
            for c in np.split(np.arange(len(a)), np.where(np.diff(a))[0] + 1):
                out[int(q[a[c[0]]])] = b[c]
    return out


def crossing(f, G):
    """Which of the segments G (n,4) really run through the inside of the convex piece f."""
    P = np.array(f)
    E = np.roll(P, -1, 0) - P
    tol = np.hypot(E[:, 0], E[:, 1]) * 1e-5
    s = E[:, 0] * (G[:, 1, None] - P[:, 1]) - E[:, 1] * (G[:, 0, None] - P[:, 0])
    r = E[:, 0] * (G[:, 3, None] - P[:, 1]) - E[:, 1] * (G[:, 2, None] - P[:, 0])
    out = ((s <= tol) & (r <= tol)).any(1)
    with np.errstate(divide="ignore", invalid="ignore"):
        t = s / (s - r)
    t0 = np.where(s < 0, t, 0.0).max(1)
    t1 = np.where((s >= 0) & (r < 0), t, 1.0).min(1)
    return ~out & (t1 - t0 >= 1e-9)


def crosses(f, seg):
    """The same test for one segment, without numpy: faster for short lists."""
    px, py, qx, qy = seg
    t0, t1, x, y = 0.0, 1.0, *f[-1]
    for x2, y2 in f:
        ex, ey = x2 - x, y2 - y
        l = (ex * ex + ey * ey) ** .5 * 1e-5
        s = ex * (py - y) - ey * (px - x)
        r = ex * (qy - y) - ey * (qx - x)
        if s <= l and r <= l:
            return False
        if s < 0:
            t0 = max(t0, s / (s - r))
        elif r < 0:
            t1 = min(t1, s / (s - r))
        x, y = x2, y2
    return t1 - t0 >= 1e-9


def split_segments(frags, segs):
    """Cut the pieces along each segment, but only the pieces the segment really runs through.

    Each piece carries just the segments that cross it: one that misses a piece also misses everything cut from it."""
    lines = []
    for px, py, qx, qy in segs:
        a, b = qy - py, px - qx
        L = (a * a + b * b) ** .5
        if L >= 1e-6:
            lines.append(((px, py, qx, qy), (a / L, b / L, (a * px + b * py) / L)))
    G = np.array([g for g, _ in lines], float).reshape(-1, 4)
    mid = (G[:, :2] + G[:, 2:]) / 2
    if not lines:
        return frags
    x0, y0 = np.minimum(G[:, :2], G[:, 2:]).min(0).tolist()
    x1, y1 = np.maximum(G[:, :2], G[:, 2:]).max(0).tolist()
    done, todo = [], []
    for f in frags:                                      # a big face with many holes: most pieces are nowhere near this one
        far = all(p[0] <= x0 for p in f) or all(p[0] >= x1 for p in f) or all(p[1] <= y0 for p in f) or all(p[1] >= y1 for p in f)
        done.append(f) if far else todo.append((f, range(len(lines)), 9e9))
    while todo:
        f, k, before = todo.pop()
        if len(k) > 40:
            k = np.asarray(k)
            k = k[crossing(f, G[k])].tolist()
        else:
            k = [i for i in k if crosses(f, lines[i][0])]
        if not k:
            done.append(f)
            continue
        if 60 < len(k) < .8 * before:                    # crowded: halve it first, so no cut runs right across the face
            q = mid[k]
            ax = int(np.argmax(np.ptp(q, 0)))
            got = [x for x in cut(f, 1. - ax, float(ax), float(np.median(q[:, ax]))) if x is not None]
            todo += [(x, k, len(k) if len(got) == 2 else 0) for x in got]
            continue
        m = k.pop(len(k) // 2)
        todo += [(x, k, before) for x in cut(f, *lines[m][1]) if x is not None]
    return done


def surface(parts):
    """parts: [(V, F, neg)] of one object -> triangles (n,3,3) of the real skin."""
    S = [s for s in (Solid(V, F, neg) for V, F, neg in parts if len(F)) if len(s.T)]
    polys, norms, src = [], [], []
    whole, wn, ws = [], [], []
    for i, A in enumerate(S):
        near = [B for j, B in enumerate(S) if j != i and (B.lo <= A.hi + TOL).all() and (B.hi >= A.lo - TOL).all()]
        tlo, thi = A.T.min(1), A.T.max(1)
        busy = [[] for _ in range(len(A.T))]
        for B in near:
            m = (tlo <= B.hi + TOL).all(1) & (thi >= B.lo - TOL).all(1)
            if B.convex and m.any():
                k = np.where(m)[0]
                keep = np.ones(len(k), bool)
                allin = np.ones(len(k), bool)
                for q in range(0, len(B.planes), 32):
                    P = B.planes[q:q + 32]
                    s = A.T[k] @ P[:, :3].T - P[:, 3]    # (k,3,p)
                    keep &= ~(s > TOL).all(1).any(1)     # wholly outside one plane: can't enter (flush faces do count)
                    allin &= (s <= TOL).all((1, 2))
                m = np.zeros(len(A.T), bool)
                m[k[keep & ~allin]] = True
            if B.convex:
                for t in np.where(m)[0]:
                    busy[t].append((B, None))
            else:
                for t, k in pairs(A, np.where(m)[0], B).items():
                    busy[t].append((B, k))
        for t, Bs in enumerate(busy):
            if not Bs:
                whole.append(A.T[t])
                wn.append(A.N[t])
                ws.append(i)
                continue
            T3, n = A.T[t], A.N[t]
            o, u = T3[0], T3[1] - T3[0]
            u = u / np.linalg.norm(u)
            uv = np.array([u, np.cross(n, u)])
            fr = [[tuple(q) for q in ((T3 - o) @ uv.T).tolist()]]
            for B, k in Bs:
                if B.convex:
                    fr = [g for f in fr for g in split_convex(f, B, o, uv, n)]
                else:
                    fr = split_segments(fr, crossings(T3, B, o, uv, n, k))
            fr = [o + np.array(f) @ uv for f in fr]
            polys += fr
            norms += [A.N[t]] * len(fr)
            src += [i] * len(fr)
    tris, tn = [np.array(whole).reshape(-1, 3, 3)], [np.array(wn).reshape(-1, 3)]
    by = {}
    for p, n, i in zip(polys, norms, src):
        for lst, x in zip(by.setdefault(len(p), ([], [], [])), (p, n, i)):
            lst.append(x)
    # classify whole polygons once, then fan them into triangles
    keep = []
    for c, n, fan, who in [(tris[0].mean(1), tn[0], tris[0], np.array(ws))] + [(np.array(P).mean(1), np.array(N), np.array(P), np.array(I)) for P, N, I in by.values()]:
        if not len(c):
            continue
        ins = [(s.inside(c - EPS * n), s.inside(c + EPS * n)) for s in S]
        none = np.zeros(len(c), bool)
        a, b = (np.logical_or.reduce([q[e] for q, s in zip(ins, S) if not s.neg] or [none])
                & ~np.logical_or.reduce([q[e] for q, s in zip(ins, S) if s.neg] or [none]) for e in (0, 1))
        ok = a != b
        hole = np.array([s.neg for s in S])[who]
        for j, s in enumerate(S):                        # two solids sharing the same face: draw it once
            p, q = ins[j]
            ok &= ~((hole == s.neg) & (who > j) & p & ~q)
            if not s.neg:
                ok &= ~(hole & ~p & q)
        k = np.where(ok)[0]
        flip = b[k]                                      # plastic on the outer side: this is the wall of a hole
        for j in range(1, fan.shape[1] - 1):
            t = fan[k][:, [0, j, j + 1]]
            t[flip] = t[flip][:, ::-1]
            keep.append(t)
    T = np.concatenate(keep) if keep else np.zeros((0, 3, 3))
    area = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    return T[area > 1e-7]


def volume(T):
    return float(np.einsum("ij,ij->i", T[:, 0], np.cross(T[:, 1], T[:, 2])).sum() / 6)


def simplify(T, limit):
    """Merge vertices on a growing grid until the mesh is small enough for a phone."""
    if len(T) <= limit:
        return T
    size = np.ptp(T.reshape(-1, 3), axis=0).max()
    cell = size / 1500
    while True:
        p = T.reshape(-1, 3)
        key = np.floor((p - p.min(0)) / cell).astype(np.int64)
        k = key[:, 0] * 73856093 ^ key[:, 1] * 19349663 ^ key[:, 2] * 83492791
        _, inv, cnt = np.unique(k, return_inverse=True, return_counts=True)
        inv = inv.reshape(-1)
        m = np.stack([np.bincount(inv, p[:, i]) for i in range(3)], 1) / cnt[:, None]
        f = inv.reshape(-1, 3)
        f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
        if len(f) <= limit:
            return m[f]
        cell *= 1.25


def normals(T, crease=32):
    """Per-corner normals: smooth across gentle bends, sharp at real edges."""
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    ln = np.linalg.norm(n, axis=1)
    u = n / np.maximum(ln, 1e-12)[:, None]
    _, inv = np.unique(np.round(T.reshape(-1, 3), 3), axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    face = np.repeat(np.arange(len(T)), 3)
    order = np.argsort(inv, kind="stable")
    g, fo = inv[order], face[order]
    start = np.r_[0, np.where(np.diff(g))[0] + 1]
    size = np.diff(np.r_[start, len(g)])
    acc = np.zeros((len(g), 3))
    cos = np.cos(np.radians(crease))
    big = size > 400                                     # a hub vertex with hundreds of slivers stays flat-shaded
    first = np.repeat(start, size)
    span = np.repeat(size, size)
    skip = np.repeat(big, size)
    acc[skip] = u[fo[skip]]
    live = np.where(~skip)[0]
    for step in range(int(size[~big].max()) if (~big).any() else 0):
        k = live[span[live] > step]
        if not len(k):
            break
        o = fo[first[k] + step]
        w = np.einsum("ij,ij->i", u[o], u[fo[k]]) > cos
        acc[k[w]] += n[o[w]]
    out = np.zeros_like(acc)
    out[order] = acc
    L = np.linalg.norm(out, axis=1)
    bad = L < 1e-12
    out[bad] = u[face[bad]]
    return out / np.where(bad, 1, L)[:, None]
