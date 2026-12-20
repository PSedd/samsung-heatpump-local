#!/usr/bin/env python3
"""Read a unit's full state (GET /device/0) and print it, one resource per line. Read-only.

  dump_state.py HOST [PORT]

Serial numbers and device IDs are replaced with <redacted> so the output is safe to share.
Uses certs/ from $SAMSUNG_AC_HOME (default: the repository root).
"""
import json, os, sys
from pathlib import Path
import cbor2
from smartthings_local.protocol.auth import FragmentingCertificateAuth
from smartthings_local.protocol.dtls_session import DtlsCoapSession

HOME = Path(os.environ.get("SAMSUNG_AC_HOME") or Path(__file__).resolve().parent.parent)
SECRET = ("serialNum", "otnDUID", "deviceId", "triggeredTime")


def redact(x):
    if isinstance(x, dict):
        return {k: "<redacted>" if v and any(s in k for s in SECRET) else redact(v) for k, v in x.items()}
    if isinstance(x, list):
        return [redact(v) for v in x]
    return x.hex() if isinstance(x, bytes) else x


if len(sys.argv) < 2:
    sys.exit(__doc__)
host, port = sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 49155
auth = FragmentingCertificateAuth.from_files(str(HOME / "certs/client.pem"), str(HOME / "certs/client.key"))
sess = DtlsCoapSession(host, port, auth=auth, on_notification=lambda *a: None)
sess.connect()
sess.start_reader()
try:
    code, body = sess.get(["device", "0"])
    print(f"GET /device/0 -> {code >> 5}.{code & 31:02d}")
    for entry in cbor2.loads(body) if body else []:
        if isinstance(entry, dict) and "href" in entry:
            print(entry["href"], json.dumps(redact(entry.get("rep"))))
finally:
    sess.close()
