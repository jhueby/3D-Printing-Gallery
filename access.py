"""Optional sign-in check for a gallery published through Cloudflare Access.

Set GALLERY_ACCESS_TEAM (team.cloudflareaccess.com), GALLERY_ACCESS_AUD (the Access app's audience tag) and
GALLERY_ACCESS_EMAILS (who may come in, separated by commas). Every request must then carry a token that Cloudflare
signed for this app and one of those people, so reaching the server directly gets nobody past the login.
"""
import base64
import hashlib
import hmac
import json
import os
import threading
import time
import urllib.request

TEAM = os.environ.get("GALLERY_ACCESS_TEAM", "")
AUD = os.environ.get("GALLERY_ACCESS_AUD", "")
EMAILS = {e.strip().lower() for e in os.environ.get("GALLERY_ACCESS_EMAILS", "").split(",") if e.strip()}
ON = bool(TEAM or AUD or EMAILS)                       # half a configuration locks everyone out rather than letting them in

_keys = {"at": 0.0, "by_kid": {}}
_keys_lock = threading.Lock()
SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def b64u(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def load_keys(force=False):
    with _keys_lock:
        age = time.time() - _keys["at"]
        if _keys["by_kid"] and age < 3600 and not (force and age > 60):
            return _keys["by_kid"]
        req = urllib.request.Request(f"https://{TEAM}/cdn-cgi/access/certs", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = json.load(r)
        _keys["by_kid"] = {k["kid"]: (int.from_bytes(b64u(k["n"]), "big"), int.from_bytes(b64u(k["e"]), "big"))
                           for k in data.get("keys", []) if k.get("kty") == "RSA"}
        _keys["at"] = time.time()
        return _keys["by_kid"]


def verify_jwt(token, keys, aud, issuer, at=None):
    """Return the claims of a valid RS256 token, or raise ValueError with a short reason."""
    at = time.time() if at is None else at
    try:
        h64, p64, s64 = token.split(".")
        header, claims, sig = json.loads(b64u(h64)), json.loads(b64u(p64)), b64u(s64)
    except Exception:
        raise ValueError("malformed")
    if header.get("alg") != "RS256":
        raise ValueError("algorithm")
    if header.get("kid") not in keys:
        raise ValueError("unknown-key")
    n, e = keys[header["kid"]]
    size = (n.bit_length() + 7) // 8
    if len(sig) != size or size < 256:
        raise ValueError("signature")
    digest = hashlib.sha256(f"{h64}.{p64}".encode()).digest()
    expected = b"\x00\x01" + b"\xff" * (size - 3 - len(SHA256_PREFIX) - 32) + b"\x00" + SHA256_PREFIX + digest
    if not hmac.compare_digest(pow(int.from_bytes(sig, "big"), e, n).to_bytes(size, "big"), expected):
        raise ValueError("signature")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < at:
        raise ValueError("expired")
    if isinstance(claims.get("nbf"), (int, float)) and claims["nbf"] > at + 60:
        raise ValueError("not-yet-valid")
    if claims.get("iss") != issuer:
        raise ValueError("issuer")
    auds = claims.get("aud")
    if aud not in (auds if isinstance(auds, list) else [auds]):
        raise ValueError("audience")
    return claims


def refuse(headers):
    """None for a signed-in person on the list, else a short reason."""
    token = headers.get("Cf-Access-Jwt-Assertion")
    if not token:
        return "no sign-in"
    if not (TEAM and AUD and EMAILS):
        return "sign-in is not set up"
    try:
        try:
            claims = verify_jwt(token, load_keys(), AUD, f"https://{TEAM}")
        except ValueError as err:
            if str(err) != "unknown-key":
                raise
            claims = verify_jwt(token, load_keys(force=True), AUD, f"https://{TEAM}")
    except ValueError as err:
        return f"sign-in refused: {err}"
    except Exception:  # noqa: BLE001 - no keys means nobody gets in
        return "sign-in could not be checked"
    return None if str(claims.get("email", "")).lower() in EMAILS else "not on the list"
