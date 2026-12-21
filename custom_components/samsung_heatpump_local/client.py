"""Blocking client for one Samsung ARTIK051 indoor unit. No Home Assistant imports.

Talks CoAP over DTLS through smartthings-local. Reads only /device/0 and /oic/d. Writes only
power, mode, setpoint, fan and swing.
"""
from __future__ import annotations

import datetime
import logging
import threading
import time

import cbor2
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from smartthings_local.protocol.auth import FragmentingCertificateAuth
from smartthings_local.protocol.dtls_probe import probe_dtls_ports
from smartthings_local.protocol.dtls_session import DtlsCoapSession

_LOGGER = logging.getLogger(__name__)

# Samsung cloud service identity that the units' factory access list grants full control to.
# Published in smartthings-local's setup_cert.py.
CLIENT_UUID = "ab0b0ac4-aae9-4958-a04d-8ec36fe1b2f9"
V = "x.com.samsung.da."
SWEEP_PORTS = (5684, *range(49152, 49161))
# A failed handshake can knock a unit off Wi-Fi for up to a minute. Never retry one fast.
BACKOFF_SECONDS = (60, 120, 300)
# /device/0 is about 5 kB and arrives in blocks. A slow transfer is not a dead session, so give
# it room, and after a timeout ask one small question before giving the session up.
READ_TIMEOUT = 35.0
LIVENESS_TIMEOUT = 5.0
SLOW_READ_LIMIT = 3
# Pause before reopening a session the unit dropped. Units do this now and then on their own.
RECONNECT_PAUSE = 5.0
CONTENT = 0x45
CHANGED = 0x44

_last_close: dict[str, float] = {}


class UnitUnavailable(Exception):
    """The unit could not be reached, or it is in a reconnect backoff window."""


class UnitSlow(UnitUnavailable):
    """One read timed out but the session still answers. Nothing was torn down."""


def mint_certificate() -> tuple[str, str]:
    """Create the self-signed client certificate the units accept. Returns (cert_pem, key_pem)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name(
        [
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, f"uuid:{CLIENT_UUID}"),
            x509.NameAttribute(NameOID.COMMON_NAME, f"urn:uuid:{CLIENT_UUID}"),
        ]
    )
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, key_encipherment=True, content_commitment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=False,
                crl_sign=False, encipher_only=False, decipher_only=False,
            ),
            critical=False,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CLIENT_AUTH, ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectAlternativeName(
                [x509.UniformResourceIdentifier(f"{p}uuid:{CLIENT_UUID}") for p in ("urn:", "uri:", "")]
            ),
            critical=False,
        )
        # Matches what `openssl x509 -req` adds. A certificate without it failed twice in testing.
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM).decode(),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        ).decode(),
    )


def _int(value) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def parse(tree) -> dict:
    """Flatten the /device/0 collection into the fields this integration uses."""
    r = {e["href"]: e.get("rep") or {} for e in tree if isinstance(e, dict) and "href" in e}
    mode = r.get("/mode/vs/0", {})
    desired = r.get("/temperature/desired/0", {})
    info = r.get("/information/vs/0", {})
    filt = r.get("/filter/airdustfilter/vs/0", {})
    # The panel light is a token in the mode options, and it is inverted: "Light_Off" means lit.
    light = next((o for o in mode.get(V + "options", []) if isinstance(o, str) and o.startswith("Light_")), None)
    software = next(
        (i.get(V + "number") for i in info.get(V + "items", []) if i.get(V + "type") == "Software"), None
    )
    return {
        "power": r.get("/power/vs/0", {}).get(V + "power") == "On",
        "mode": (mode.get(V + "modes") or [None])[0],
        "supported_modes": list(mode.get(V + "supportedModes", [])),
        "target": desired.get("temperature"),
        "current": r.get("/temperature/current/0", {}).get("temperature"),
        "units": desired.get("units", "F"),
        "range": list(desired.get("range", [47, 86])),
        "fan": r.get("/wind/strength/vs/0", {}).get(V + "modes"),
        "swing": r.get("/wind/direction/vs/0", {}).get(V + "modes"),
        "display_light": None if light is None else light == "Light_Off",
        "humidity": _int(r.get("/humidity/vs/0", {}).get(V + "fivepercentHumidity")),
        "filter_usage": _int(filt.get(V + "filterUsage")),
        "filter_status": filt.get(V + "filterStatus"),
        "model": info.get(V + "description"),
        "software": software,
    }


class Unit:
    """One indoor unit. All methods block; call them from an executor."""

    def __init__(self, host: str, cert_pem: str, key_pem: str, port: int = 49155) -> None:
        self.host = host
        self.port = port
        self._cert, self._key = cert_pem, key_pem
        self._sess: DtlsCoapSession | None = None
        self._lock = threading.Lock()
        self._fails = 0          # consecutive failed handshakes
        self._slow = 0           # consecutive read timeouts on a session that still answers
        self._retry_at = 0.0
        self.stats = {"sessions_opened": 0, "sessions_lost": 0, "slow_reads": 0, "handshake_failures": 0}
        self.state: dict | None = None
        self.raw: list | None = None    # last /device/0 collection, kept for diagnostics

    # -- session ---------------------------------------------------------
    def _connect(self) -> None:
        if time.monotonic() < self._retry_at:
            raise UnitUnavailable(f"{self.host}: waiting before reconnecting")
        # A new session straight after the previous one closed has made units drop off Wi-Fi.
        gap = time.monotonic() - _last_close.get(self.host, 0.0)
        if gap < 10:
            time.sleep(10 - gap)
        try:
            # Connect straight to the last known port. A ClientHello probe sent just before the
            # handshake collided with it in testing (2 failures in 4 tries, against none in about
            # ten direct connects). Probe only after two failed handshakes, to find a port that has
            # moved, and then give the unit time to settle.
            if self._fails >= 2:
                probe = probe_dtls_ports(self.host, SWEEP_PORTS, preferred_port=self.port)
                if not probe.selected_port:
                    raise UnitUnavailable(f"{self.host}: no DTLS answer ({probe.outcome})")
                self.port = probe.selected_port
                time.sleep(15)
            auth = FragmentingCertificateAuth(certificate_pem=self._cert, private_key_pem=self._key)
            sess = DtlsCoapSession(self.host, self.port, auth=auth, on_notification=lambda *a: None)
            sess.connect()
            sess.start_reader()
            self._sess = sess
            self.stats["sessions_opened"] += 1
            _LOGGER.debug("%s: session opened on port %s", self.host, self.port)
        except Exception as err:
            self._failed()
            if isinstance(err, UnitUnavailable):
                raise
            raise UnitUnavailable(f"{self.host}: {type(err).__name__}: {err}") from err

    def _failed(self) -> None:
        """A handshake failed. Back off for a long time before the next one."""
        self._drop()
        wait = BACKOFF_SECONDS[min(self._fails, len(BACKOFF_SECONDS) - 1)]
        self._fails += 1
        self.stats["handshake_failures"] += 1
        self._retry_at = time.monotonic() + wait
        _LOGGER.debug("%s: handshake failed, waiting %s s", self.host, wait)

    def _lost(self, err: Exception) -> None:
        """An open session stopped working. Close it and allow a prompt reconnect."""
        self._drop()
        self._slow = 0
        self.stats["sessions_lost"] += 1
        self._retry_at = time.monotonic() + RECONNECT_PAUSE
        _LOGGER.debug("%s: session lost (%s: %s)", self.host, type(err).__name__, err)

    def _answers(self) -> bool:
        """One small read to tell a slow transfer from a session the unit has abandoned."""
        try:
            self._sess.get(["oic", "d"], timeout=LIVENESS_TIMEOUT)
        except Exception:  # noqa: BLE001
            return False
        return True

    def _drop(self) -> None:
        if self._sess is not None:
            try:
                self._sess.close()
            except Exception:  # noqa: BLE001
                pass
            _last_close[self.host] = time.monotonic()
        self._sess = None

    def close(self) -> None:
        with self._lock:
            self._drop()

    def _get(self, path: list[str], timeout: float = 10.0):
        if self._sess is None:
            self._connect()
        try:
            code, body = self._sess.get(path, timeout=timeout)
        except TimeoutError as err:
            if self._slow + 1 < SLOW_READ_LIMIT and self._answers():
                self._slow += 1
                self.stats["slow_reads"] += 1
                _LOGGER.debug("%s: read timed out but the session answers (%s in a row)", self.host, self._slow)
                raise UnitSlow(f"{self.host}: read timed out, session kept") from err
            self._lost(err)
            raise UnitUnavailable(f"{self.host}: {type(err).__name__}: {err}") from err
        except Exception as err:
            self._lost(err)
            raise UnitUnavailable(f"{self.host}: {type(err).__name__}: {err}") from err
        if code != CONTENT:
            raise UnitUnavailable(f"{self.host}: GET /{'/'.join(path)} returned {code >> 5}.{code & 31:02d}")
        self._fails = 0
        self._slow = 0
        return cbor2.loads(body) if body else None

    # -- reads -----------------------------------------------------------
    def read(self) -> dict:
        with self._lock:
            self.raw = self._get(["device", "0"], timeout=READ_TIMEOUT)
            self.state = parse(self.raw)
            return self.state

    def device_id(self) -> str | None:
        """OCF device ID, stable across address changes. None if the unit does not report one."""
        with self._lock:
            try:
                rep = self._get(["oic", "d"])
            except UnitUnavailable:
                return None
            return rep.get("di") if isinstance(rep, dict) else None

    # -- writes ----------------------------------------------------------
    def _post(self, path: list[str], body: dict) -> bool:
        if self._sess is None:
            self._connect()
        try:
            code, _ = self._sess.post(path, cbor2.dumps(body))
        except Exception as err:
            self._lost(err)
            raise UnitUnavailable(f"{self.host}: {type(err).__name__}: {err}") from err
        ok = code == CHANGED
        if not ok:
            _LOGGER.warning("%s: POST /%s %s returned %d.%02d", self.host, "/".join(path), body, code >> 5, code & 31)
        return ok

    def set_power(self, on: bool) -> bool:
        with self._lock:
            return self._post(["power", "vs", "0"], {V + "power": "On" if on else "Off"})

    def set_mode(self, mode: str) -> bool:
        with self._lock:
            # This firmware answers 4.00 when asked for the mode it is already in.
            if self.state and self.state.get("mode") == mode:
                return True
            return self._post(["mode", "vs", "0"], {V + "modes": [mode]})

    def set_target(self, temperature: float) -> bool:
        with self._lock:
            return self._post(["temperature", "desired", "0"], {"temperature": int(round(temperature))})

    def set_fan(self, code: str) -> bool:
        with self._lock:
            return self._post(["wind", "strength", "vs", "0"], {V + "modes": code})

    def set_display_light(self, on: bool) -> bool:
        with self._lock:
            # Send the one token only. Rewriting the whole options list is reverted by this firmware.
            return self._post(["mode", "vs", "0"], {V + "options": ["Light_Off" if on else "Light_On"]})

    def set_swing(self, code: str) -> bool:
        with self._lock:
            return self._post(["wind", "direction", "vs", "0"], {V + "modes": code})
