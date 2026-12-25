import http.client
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
PORT = 8197
os.environ.update(GALLERY_DATA=TMP.name, GALLERY_LIBRARY=str(ROOT / "examples"), GALLERY_PORT=str(PORT))
for k in ("HOST", "SERIAL", "ACCESS_CODE"):
    os.environ.pop("BAMBU_" + k, None)
sys.path.insert(0, str(ROOT))
import build  # noqa: E402
import find  # noqa: E402
import make_examples as ex  # noqa: E402
import solid  # noqa: E402

CUBE = ex.box(0, 0, 0, 10, 10, 10)


class CutOuts(unittest.TestCase):
    def volume(self, *solids):
        return solid.volume(ex.part(*solids))

    def test_plain_cube(self):
        self.assertAlmostEqual(self.volume((CUBE, False)), 1000, places=3)

    def test_overlapping_cubes_count_once(self):
        self.assertAlmostEqual(self.volume((CUBE, False), (ex.box(5, 0, 0, 15, 10, 10), False)), 1500, places=2)

    def test_hole_through(self):
        self.assertAlmostEqual(self.volume((CUBE, False), (ex.box(3, 3, -1, 7, 7, 11), True)), 840, places=2)

    def test_pocket_flush_with_the_top(self):
        self.assertAlmostEqual(self.volume((CUBE, False), (ex.box(3, 3, 5, 7, 7, 10), True)), 920, places=2)


class Server(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build.build(workers=2, say=lambda *a, **k: None)
        cls.p = subprocess.Popen([sys.executable, str(ROOT / "server.py"), "--no-printer", "--no-scan"], stdout=subprocess.DEVNULL)
        for _ in range(100):
            try:
                cls.ask("GET", "/api/live")
                return
            except OSError:
                time.sleep(.1)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.p.terminate()
        cls.p.wait()

    @staticmethod
    def ask(method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
        h = {"Content-Type": "application/json", "X-Gallery": "1"} if method == "POST" else {}
        c.request(method, path, json.dumps(body) if body is not None else None, {**h, **{k.replace("_", "-"): v for k, v in headers.items()}})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def state(self):
        return json.loads(self.ask("GET", "/api/state")[1])

    def test_examples_are_all_converted(self):
        s = self.state()
        self.assertEqual(len(s["designs"]), 4)
        self.assertFalse([f["name"] for f in s["files"].values() if f["error"]])
        for i in s["files"]:
            self.assertEqual(self.ask("GET", "/mesh/" + i)[0], 200)

    def test_past_and_unsure_prints(self):
        by = {f["name"]: f["st"]["state"] for f in self.state()["files"].values()}
        self.assertEqual((by["rail_clip_v1.stl"], by["rail_clip_v2.stl"], by["desk_hook.stl"]), ("printed", "none", "unsure"))

    def test_mark_and_undo(self):
        fid = next(i for i, f in self.state()["files"].items() if f["name"] == "parts_tray.3mf")
        self.assertEqual(self.ask("POST", "/api/mark", dict(file=fid, printed=2))[0], 200)
        self.assertEqual(self.state()["files"][fid]["st"]["printed"], 2)
        self.ask("POST", "/api/mark", dict(file=fid, printed=None))
        self.assertEqual(self.state()["files"][fid]["st"]["printed"], 0)

    def test_refusals(self):
        fid = next(iter(self.state()["files"]))
        ok = dict(file=fid, printed=1)
        self.assertEqual(self.ask("GET", "/api/state", Host="evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/mark", ok, X_Gallery="0")[0], 403)
        self.assertEqual(self.ask("POST", "/api/mark", ok, Origin="http://evil.example")[0], 403)
        self.assertEqual(self.ask("POST", "/api/mark", dict(file=fid, printed=-1))[0], 400)
        self.assertEqual(self.ask("POST", "/api/mark", dict(file="nope", printed=1))[0], 404)
        for path in ("/../server.py", "/%2e%2e/.env", "/.env", "/mesh/../../.env", "/data/marks.json"):
            self.assertEqual(self.ask("GET", path)[0], 404, path)

    def test_pictures_can_be_webp_or_png(self):
        import server
        self.assertEqual(server.picture(b"RIFF\0\0\0\0WEBPVP8 "), "image/webp")
        self.assertEqual(server.picture(b"\x89PNG\r\n\x1a\n...."), "image/png")
        self.assertIsNone(server.picture(b"<svg onload=x>"))

    def test_find_an_id(self):
        out = "\n".join(find.find("Rail clip [print:rail-clip]"))
        self.assertIn("version 2 of 2 (current)", out)
        self.assertIn("rail_clip_v2.stl", out)


if __name__ == "__main__":
    unittest.main()
