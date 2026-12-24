"""The sign-in check: only a token signed by the right key, for this app, in date, for a listed person gets in."""
import base64
import hashlib
import json
import math
import random
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import access as A  # noqa: E402


def prime(bits, rnd):
    while True:
        n = rnd.getrandbits(bits) | (3 << (bits - 2)) | 1
        if all(n % p for p in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31)) and all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7)):
            return n


def key(seed):
    rnd, e = random.Random(seed), 65537
    while True:
        p, q = prime(1024, rnd), prime(1024, rnd)
        phi = (p - 1) * (q - 1)
        if p != q and math.gcd(e, phi) == 1 and (p * q).bit_length() == 2048:
            return p * q, e, pow(e, -1, phi)


def enc(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def token(k, kid="k1", alg="RS256", **claims):
    c = dict(iss="https://team.example", aud=["app"], exp=time.time() + 600, email="me@example.com") | claims
    head = enc(json.dumps(dict(alg=alg, kid=kid)).encode()) + "." + enc(json.dumps(c).encode())
    m = b"\x00\x01" + b"\xff" * (256 - 3 - 19 - 32) + b"\x00" + A.SHA256_PREFIX + hashlib.sha256(head.encode()).digest()
    return head + "." + enc(pow(int.from_bytes(m, "big"), k[2], k[0]).to_bytes(256, "big"))


class Access(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.good, cls.other = key(1), key(2)
        A.TEAM, A.AUD, A.EMAILS = "team.example", "app", {"me@example.com"}
        A.load_keys = lambda force=False: {"k1": cls.good[:2]}

    def why(self, t):
        return A.refuse({"Cf-Access-Jwt-Assertion": t} if t else {})

    def test_owner_gets_in(self):
        self.assertIsNone(self.why(token(self.good)))
        self.assertIsNone(self.why(token(self.good, email="Me@Example.com")))

    def test_everyone_else_is_refused(self):
        ok = token(self.good)
        h, p, s = ok.split(".")
        forged = enc(json.dumps(dict(iss="https://team.example", aud=["app"], exp=time.time() + 600, email="me@example.com", x=1)).encode())
        for name, t in dict(none=None, junk="abc", empty="..", wrong_key=token(self.other), edited=f"{h}.{forged}.{s}", unsigned=f"{enc(json.dumps(dict(alg='none', kid='k1')).encode())}.{p}.",
                            hs256=token(self.good, alg="HS256"), unknown_key=token(self.good, kid="zz"), expired=token(self.good, exp=time.time() - 5), no_expiry=token(self.good, exp=None),
                            other_app=token(self.good, aud=["other"]), other_team=token(self.good, iss="https://evil.example"), stranger=token(self.good, email="you@example.com"),
                            no_email=token(self.good, email=None), not_yet=token(self.good, nbf=time.time() + 900)).items():
            with self.subTest(name):
                self.assertTrue(self.why(t))

    def test_half_a_setup_lets_nobody_in(self):
        t, A.EMAILS = token(self.good), set()
        try:
            self.assertTrue(self.why(t))
        finally:
            A.EMAILS = {"me@example.com"}


if __name__ == "__main__":
    unittest.main()
