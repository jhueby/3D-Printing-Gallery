"""Makes the bundled example parts from scratch: a rail clip, a desk hook, a drain-style strainer and a parts tray."""
import json
from pathlib import Path
import struct
import zipfile
import numpy as np
import solid

OUT = Path(__file__).resolve().parent / "examples"


def prism(outline, z0, z1):
    """A convex outline (counter-clockwise) pulled up from z0 to z1."""
    P, n = np.asarray(outline, float), len(outline)
    V = np.r_[np.c_[P, np.full(n, z0)], np.c_[P, np.full(n, z1)]]
    F = [[0, i + 1, i] for i in range(1, n - 1)] + [[n, n + i, n + i + 1] for i in range(1, n - 1)]
    for i in range(n):
        j = (i + 1) % n
        F += [[i, j, n + j], [i, n + j, n + i]]
    return V, np.array(F)


def box(x0, y0, z0, x1, y1, z1):
    return prism([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], z0, z1)


def disc(r, z0, z1, x=0, y=0, n=64):
    a = np.arange(n) * 2 * np.pi / n
    return prism(np.c_[x + r * np.cos(a), y + r * np.sin(a)], z0, z1)


def part(*solids):
    """solids: (mesh, True for a cut-out)"""
    return solid.surface([(V, F, neg) for (V, F), neg in solids])


def stl(name, T):
    n = np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    rec = np.zeros(len(T), np.dtype([("n", "<3f4"), ("v", "<9f4"), ("c", "<u2")]))
    rec["n"], rec["v"] = n, T.reshape(-1, 9)
    (OUT / name).write_bytes(b"3D Printing Gallery example".ljust(80, b" ") + struct.pack("<I", len(T)) + rec.tobytes())


def threemf(name, objects):
    """A plain 3MF with one object per (name, triangles)."""
    res, items = "", ""
    for k, (title, T) in enumerate(objects, 1):
        V, idx = np.unique(np.round(T.reshape(-1, 3), 4), axis=0, return_inverse=True)
        res += f'<object id="{k}" name="{title}" type="model"><mesh><vertices>' + "".join(f'<vertex x="{x:g}" y="{y:g}" z="{z:g}"/>' for x, y, z in V) + "</vertices><triangles>"
        res += "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in idx.reshape(-1, 3)) + "</triangles></mesh></object>"
        items += f'<item objectid="{k}"/>'
    xml = f'<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>{res}</resources><build>{items}</build></model>'
    with zipfile.ZipFile(OUT / name, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="r0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", xml)


def clip(gap):
    return part((disc(16, 0, 14), False), (box(-9, -26, 0, 9, -8, 14), False), (disc(11.2, -1, 15), True), (box(-gap, 0, -1, gap, 20, 15), True),
                (disc(2.6, -1, 15, 0, -20), True))


def hook():
    return part((box(0, 0, 0, 6, 70, 24), False), (box(0, 64, 0, 44, 70, 24), False), (box(38, 44, 0, 44, 70, 24), False), (box(0, 0, 0, 46, 6, 24), False),
                (box(40, 0, 0, 46, 22, 24), False), (box(-1, 28, 7, 7, 46, 17), True))


def strainer():
    holes = [(disc(2.4, -1, 5, r * np.cos(a), r * np.sin(a), 24), True) for r, n in ((9, 6), (18, 12), (27, 18)) for a in np.arange(n) * 2 * np.pi / n]
    return part((disc(45, 0, 3, n=96), False), (disc(36, 2, 12, n=96), False), (disc(33, 3, 13, n=96), True), *holes, (disc(2.4, -1, 5, n=24), True))


def tray():
    cells = [(box(3 + i * 39, 3 + j * 39, 2.4, 39 + i * 39, 39 + j * 39, 30), True) for i in range(3) for j in range(2)]
    return part((box(0, 0, 0, 120, 81, 24), False), *cells)


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    stl("rail_clip_v1.stl", clip(7.0))
    stl("rail_clip_v2.stl", clip(8.5))
    stl("desk_hook.stl", hook())
    stl("strainer.stl", strainer())
    T = tray()
    threemf("parts_tray.3mf", [("Tray", T), ("Divider", part((box(0, 90, 0, 36, 92, 20), False)))])
    (OUT / "designs.json").write_text(json.dumps(dict(
        designs=[
            dict(id="rail-clip", title="Rail clip", group="Desk", blurb="Snaps onto a 22 mm rail. Version 2 has a wider mouth.", pieces=[dict(name="Clip", want=4, files=["rail_clip_v1.stl", "rail_clip_v2.stl"])]),
            dict(id="desk-hook", title="Headset hook", group="Desk", blurb="Slides over the edge of a desk up to 32 mm thick.", files=["desk_hook.stl"]),
            dict(id="strainer", title="Sink strainer", group="Kitchen", blurb="Catches what the drain shouldn't.", files=["strainer.stl"]),
            dict(id="parts-tray", title="Parts tray", group="Workshop", blurb="Six bins for screws, with a loose divider.", files=["parts_tray.3mf"])],
        past_prints=[dict(file="rail_clip_v1.stl", when="2026-12-01", note="Mouth too tight"), dict(file="strainer.stl", when="2026-12-05 18:30")],
        unsure=["desk_hook.stl"]), indent=2) + "\n", "utf-8")
