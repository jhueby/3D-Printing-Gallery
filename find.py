"""Turn an ID copied from the gallery back into its files.   python find.py "print:drain/3cbb2a24a430"

print:<model> names a whole model; print:<model>/<file> names one exact version of one piece.
The file part alone is enough: it comes from the file's path, so it survives a model being renamed."""
import json, re, sys

import designs as D
import history as H


def find(text):
    cat = json.loads((H.DATA / "catalog.json").read_text(encoding="utf-8"))
    out = []
    for did, fid in re.findall(r"print:([\w-]+)(?:/([0-9a-f]{12}))?", text):
        fid = fid or (did[4:] if did.startswith("new-") else "")
        hits = [d for d in cat["designs"] if any(fid in p["files"] for p in d["pieces"])] if fid else [d for d in cat["designs"] if d["id"] == did]
        if not hits:
            out.append(f"{did}/{fid}: not in the gallery")
        for d in hits:
            out.append(f"{d['title']}  (model {d['id']})")
            for p in d["pieces"]:
                for n, f in enumerate(p["files"], 1):
                    if not fid or f == fid:
                        out.append(f"  {p['name']}, version {n} of {len(p['files'])}{' (current)' if n == len(p['files']) else ''}: {D.ROOT / cat['files'][f]['path']}")
    return out or ["No print: ID in that text"]


if __name__ == "__main__":
    print("\n".join(find(" ".join(sys.argv[1:]))))
