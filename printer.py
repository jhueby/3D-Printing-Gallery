"""Read-only status link to a Bambu Lab printer on the local network (standard library only).

It logs in to the printer's own MQTT service (TLS, port 8883) with the access code shown on the printer's screen, asks
for a status report, and listens. It has no code to start, stop, move or heat anything.

The printer's certificate is self-signed, so its fingerprint is remembered on first use and the link is refused if it
ever changes. The access code is never logged.
"""
import hashlib
import json
import os
import queue
import random
import socket
import ssl
import struct
import sys
import threading
import time
from pathlib import Path


def log(*a):
    print("[printer]", *a, file=sys.stderr, flush=True)


def _parse_env(path: Path) -> dict:
    cfg = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    return cfg


def load_env(path) -> dict:
    """BAMBU_HOST, BAMBU_SERIAL and BAMBU_ACCESS_CODE from a .env file, the environment, or a shared secrets file
    (BAMBU_SECRETS_FILE, whose names start with BAMBU_SECRETS_PREFIX). The environment wins."""
    cfg = _parse_env(Path(path))
    if cfg.get("BAMBU_SECRETS_FILE"):
        sec, prefix = _parse_env(Path(cfg["BAMBU_SECRETS_FILE"])), cfg.get("BAMBU_SECRETS_PREFIX") or os.environ.get("BAMBU_SECRETS_PREFIX", "BAMBU_")
        for k in ("HOST", "SERIAL", "ACCESS_CODE"):
            if not cfg.get("BAMBU_" + k) and sec.get(prefix + k):
                cfg["BAMBU_" + k] = sec[prefix + k]
    cfg.update({k: v for k, v in os.environ.items() if k.startswith("BAMBU_") and v})
    return cfg


def _tls_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # self-signed Bambu CA; pinned below instead
    return ctx


def check_pin(endpoint: str, der: bytes, file: Path) -> str:
    fp = hashlib.sha256(der or b"").hexdigest()
    pins = {}
    if file.exists():
        try:
            pins = json.loads(file.read_text())
        except Exception:
            pins = {}
    if endpoint not in pins:
        pins[endpoint] = fp
        file.write_text(json.dumps(pins, indent=2))
        log(f"pinned TLS cert for {endpoint}: {fp[:16]}...")
    elif pins[endpoint] != fp:
        raise ssl.SSLError(
            f"TLS certificate for {endpoint} CHANGED (pinned {pins[endpoint][:16]}..., "
            f"got {fp[:16]}...). Refusing to connect. If the printer was reset or "
            f"replaced, delete {file.name} to re-pin.")
    return fp


def _enc_len(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n:
            b |= 0x80
        out.append(b)
        if not n:
            return bytes(out)


def _s(x) -> bytes:
    b = x.encode() if isinstance(x, str) else x
    return struct.pack("!H", len(b)) + b


def _recv_exact(sock, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("socket closed by printer")
        buf += chunk
    return bytes(buf)


def deep_merge(dst: dict, src: dict) -> None:
    for k, v in src.items():
        if isinstance(v, dict) and isinstance(dst.get(k), dict):
            deep_merge(dst[k], v)
        else:
            dst[k] = v


STAGES = {
    -1: "idle", 255: "idle", 0: "printing", 1: "auto bed leveling", 2: "heatbed preheating",
    3: "vibration compensation", 4: "changing filament", 5: "M400 pause",
    6: "paused: filament runout", 7: "heating hotend", 8: "calibrating extrusion",
    9: "scanning bed surface", 10: "inspecting first layer", 11: "identifying build plate",
    12: "calibrating micro lidar", 13: "homing toolhead", 14: "cleaning nozzle tip",
    15: "checking extruder temperature", 16: "paused by user", 17: "paused: front cover fell",
    18: "calibrating micro lidar", 19: "calibrating extrusion flow",
    20: "paused: nozzle temperature malfunction", 21: "paused: bed temperature malfunction",
    22: "unloading filament", 23: "paused: skip step", 24: "loading filament",
    25: "calibrating motor noise", 26: "paused: AMS lost",
    27: "paused: heatbreak fan low speed", 28: "paused: chamber temperature error",
    29: "cooling chamber", 30: "paused by G-code", 31: "motor noise showoff",
    32: "paused: nozzle filament covered", 33: "paused: cutter error",
    34: "paused: first layer error", 35: "paused: nozzle clog",
}


class Printer:
    def __init__(self, host: str, serial: str, access_code: str, pins: Path):
        self.pins, self.host, self.serial, self._code = pins, host, serial, access_code
        self.state: dict = {}
        self.lock = threading.Lock()
        self.outq: "queue.Queue[bytes]" = queue.Queue()
        self.connected = threading.Event()
        self.got_status = threading.Event()
        self.last_error: str | None = None
        self.last_msg_at = 0.0
        self._seq = random.randint(1000, 9000)
        self._thread: threading.Thread | None = None

    # ---------------------------------------------------------- lifecycle
    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="bambu-mqtt", daemon=True)
        self._thread.start()

    def next_seq(self) -> str:
        self._seq += 1
        return str(self._seq)

    def _connect(self):
        raw = socket.create_connection((self.host, 8883), timeout=10)
        s = _tls_ctx().wrap_socket(raw)
        check_pin(f"{self.host}:8883", s.getpeercert(binary_form=True), self.pins)
        cid = "print-gallery-%06x" % random.getrandbits(24)
        body = (_s("MQTT") + bytes([4, 0xC2]) + struct.pack("!H", 60)
                + _s(cid) + _s("bblp") + _s(self._code))
        s.sendall(b"\x10" + _enc_len(len(body)) + body)
        ack = _recv_exact(s, 4)
        if ack[0] != 0x20:
            raise ConnectionError(f"unexpected CONNACK {ack.hex()}")
        if ack[3] != 0:
            raise PermissionError({4: "printer rejected the access code (bad user/password)",
                                   5: "printer says not authorized"}.get(ack[3], f"CONNACK rc={ack[3]}"))
        body = struct.pack("!H", 1) + _s(f"device/{self.serial}/report") + b"\x00"
        s.sendall(b"\x82" + _enc_len(len(body)) + body)
        return s

    def _run(self):
        backoff = 2
        while True:
            s = None
            try:
                s = self._connect()
                self.connected.set()
                self.last_error, backoff = None, 2
                log("MQTT connected")
                self._ask_status()
                last_ping = time.time()
                while True:
                    # all socket I/O happens on this thread (SSL objects aren't thread-safe)
                    while not self.outq.empty():
                        s.sendall(self.outq.get_nowait())
                    if time.time() - last_ping > 30:
                        s.sendall(b"\xc0\x00")
                        last_ping = time.time()
                    s.settimeout(0.25)
                    try:
                        b0 = _recv_exact(s, 1)[0]
                    except (socket.timeout, TimeoutError):
                        continue
                    s.settimeout(20)
                    mult, n = 1, 0
                    while True:
                        d = _recv_exact(s, 1)[0]
                        n += (d & 0x7F) * mult
                        mult *= 128
                        if not d & 0x80:
                            break
                    self._handle(b0, _recv_exact(s, n) if n else b"")
            except Exception as e:  # noqa: BLE001
                self.last_error = f"{type(e).__name__}: {e}"
                log("MQTT error:", self.last_error)
            finally:
                self.connected.clear()
                if s is not None:
                    try:
                        s.close()
                    except Exception:
                        pass
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)

    def _handle(self, b0: int, body: bytes):
        if b0 >> 4 != 3:  # only PUBLISH carries data
            return
        tl = struct.unpack("!H", body[:2])[0]
        i = 2 + tl + (2 if (b0 >> 1) & 3 else 0)
        try:
            msg = json.loads(body[i:].decode("utf-8", "replace"))
        except Exception:
            return
        self.last_msg_at = time.time()
        for sec, val in msg.items():
            if not isinstance(val, dict):
                continue
            if val.get("command") == "push_status":
                with self.lock:  # some models send only what changed
                    deep_merge(self.state.setdefault(sec, {}), val)
                self.got_status.set()

    def _ask_status(self):
        """The one message this client ever sends: "report everything"."""
        body = _s(f"device/{self.serial}/request") + json.dumps({"pushing": {"command": "pushall", "version": 1, "push_target": 1, "sequence_id": self.next_seq()}}).encode()
        self.outq.put(b"\x30" + _enc_len(len(body)) + body)

    def summary(self) -> dict:
        """The few fields the gallery shows."""
        with self.lock:
            p = json.loads(json.dumps(self.state.get("print", {})))
        g, stage = p.get, p.get("stg_cur")
        return dict(job=str(g("subtask_id") or g("task_id") or ""), state=g("gcode_state"), stage=STAGES.get(stage, stage), file=g("subtask_name") or g("gcode_file"),
                    progress_pct=g("mc_percent"), remaining_min=g("mc_remaining_time"), layer=f"{g('layer_num')}/{g('total_layer_num')}" if g("total_layer_num") else None,
                    nozzle_c=g("nozzle_temper"), bed_c=g("bed_temper"), print_error=g("print_error") or None,
                    trays=[dict(slot=int(t.get("id") or 0) + 1, type=t["tray_type"], color="#" + (t.get("tray_color") or "808080")[:6])
                           for u in (g("ams") or {}).get("ams") or [] for t in u.get("tray") or [] if t.get("tray_type")])
