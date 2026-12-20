#!/usr/bin/env python3
"""Check whether a host answers Samsung's local DTLS endpoint. Stateless: one ClientHello per port,
no handshake, no credentials.

  probe.py HOST [HOST...]            try the usual port (49155)
  probe.py --sweep HOST [HOST...]    also try 5684 and 49152-49160

Give it the addresses of your units. Wait ten seconds or more between a --sweep and any real
session: a sweep straight before a handshake knocked one of the test units off Wi-Fi.
"""
import sys
from smartthings_local.protocol.dtls_probe import probe_dtls_ports

args = [a for a in sys.argv[1:] if a != "--sweep"]
ports = (5684, *range(49152, 49161)) if "--sweep" in sys.argv else (49155,)
if not args:
    sys.exit(__doc__)
for host in args:
    r = probe_dtls_ports(host, ports, preferred_port=49155)
    print(f"{host}: {r.outcome}" + (f", DTLS on UDP {r.selected_port}" if r.selected_port else ""))
