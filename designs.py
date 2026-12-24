"""Where your files are and what they mean.

Point GALLERY_LIBRARY at the folder that holds your .3mf and .stl files. Without it, ./library is used, or the bundled
examples if that is empty. Every model in the folder shows up on its own; an optional designs.json next to them adds
titles, groups, pieces, versions and past prints. See the README for its format.
"""
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOOK_FOR = ["**/*.3mf", "**/*.stl", "**/*.3MF", "**/*.STL"]
ENV = Path(os.environ.get("GALLERY_ENV", HERE / ".env"))


def _library():
    if os.environ.get("GALLERY_LIBRARY"):
        return Path(os.environ["GALLERY_LIBRARY"]).expanduser().resolve()
    own = HERE / "library"
    return own if own.is_dir() and any(next(own.glob(p), None) for p in LOOK_FOR) else HERE / "examples"


ROOT = _library()
_cfg = json.loads((ROOT / "designs.json").read_text("utf-8")) if (ROOT / "designs.json").exists() else {}


def _design(d):
    pieces = d.get("pieces") or [dict(name="Plate", files=d["files"])]
    return dict(d, group=d.get("group", "Models"), blurb=d.get("blurb", ""), pieces=[dict(name=p["name"], want=p.get("want", 1), files=p["files"]) for p in pieces])


DESIGNS = [_design(d) for d in _cfg.get("designs", [])]
IGNORE = _cfg.get("ignore", [])                        # skip files whose path contains any of these
SEED = [(p["file"], p["when"], p.get("result", "printed"), "notes", p.get("note", "")) for p in _cfg.get("past_prints", [])]
UNSURE = _cfg.get("unsure", [])                        # sent, but nobody knows how it ended: the page asks


def more_runs():
    """Hook for another record of past prints: return [{name, start, end, result, source}], times in seconds."""
    return []
