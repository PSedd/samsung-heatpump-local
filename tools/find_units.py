#!/usr/bin/env python3
"""Find Samsung indoor units on a network. Standard library only, no credentials.

  find_units.py 192.0.2.0/24            look for units answering on UDP 49155
  find_units.py 192.0.2.0/24 --band     also try 5684 and 49152-49160 (other models may differ)

Sends one DTLS ClientHello per address and lists the hosts that answer with a
HelloVerifyRequest. That exchange leaves no session on the unit. Each responder is then asked
for its public OCF identity over plaintext CoAP to show what it is.

Wait a minute after running this before setting a unit up: a probe sent just before a real
handshake has made units drop off Wi-Fi.
"""
import ipaddress, os, select, socket, struct, sys, time

BAND = (5684, *range(49152, 49161))


def client_hello() -> bytes:
    suites = b"".join(struct.pack(">H", s) for s in (0xC0AE, 0xC0AC, 0xC02B, 0xC023, 0x00FF))
    ext = struct.pack(">HHH", 10, 4, 2) + struct.pack(">H", 23)          # supported_groups: secp256r1
    ext += struct.pack(">HHB", 11, 2, 1) + b"\x00"                       # ec_point_formats
    ext += struct.pack(">HHH", 13, 6, 4) + bytes([4, 3, 4, 1])           # signature_algorithms
    body = b"\xfe\xfd" + os.urandom(32) + b"\x00\x00" + struct.pack(">H", len(suites)) + suites
    body += b"\x01\x00" + struct.pack(">H", len(ext)) + ext
    n = len(body).to_bytes(3, "big")
    handshake = b"\x01" + n + b"\x00\x00\x00\x00\x00" + n + body
    return b"\x16\xfe\xff\x00\x00" + b"\x00" * 6 + struct.pack(">H", len(handshake)) + handshake


def sweep(hosts, ports, wait=4.0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    for host in hosts:
        for port in ports:
            try:
                sock.sendto(client_hello(), (str(host), port))
            except OSError:
                pass
        time.sleep(0.01)
    found, end = {}, time.time() + wait
    while time.time() < end:
        if select.select([sock], [], [], 0.3)[0]:
            data, (ip, port) = sock.recvfrom(4096)
            if len(data) > 13 and data[0] == 22 and data[13] == 3:     # handshake, HelloVerifyRequest
                found[ip] = port
    return found


def coap_get(host, path, wait=3.0):
    """Plaintext CoAP GET. The unit answers from a different source port, so open return paths first."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    for port in range(49152, 49200):
        sock.sendto(b"\x00", (host, port))
    time.sleep(0.2)
    for accept in (None, 10000):
        token = os.urandom(2)
        packet, prev = bytes([0x42, 0x01]) + os.urandom(2) + token, 0
        for seg in path:
            packet += bytes([((11 - prev) << 4) | len(seg)]) + seg.encode()
            prev = 11
        if accept is not None:
            packet += bytes([((17 - prev) << 4) | 2]) + struct.pack(">H", accept)
        sock.sendto(packet, (host, 5683))
    best, end = b"", time.time() + wait
    while time.time() < end:
        if select.select([sock], [], [], 0.3)[0]:
            data, addr = sock.recvfrom(65535)
            if addr[0] == host and len(data) > 8 and data[1] == 0x45 and len(data) > len(best):
                best = data
    return best


def text_after(payload: bytes, key: bytes) -> str | None:
    """Value of a CBOR text field, found by its key bytes. Enough for the flat OCF identity maps."""
    i = payload.find(key)
    if i < 0:
        return None
    i += len(key)
    head = payload[i]
    if 0x60 <= head <= 0x77:
        n, i = head - 0x60, i + 1
    elif head == 0x78:
        n, i = payload[i + 1], i + 2
    else:
        return None
    return payload[i:i + n].decode("utf-8", "replace")


def main():
    args = [a for a in sys.argv[1:] if a != "--band"]
    if len(args) != 1:
        sys.exit(__doc__)
    net = ipaddress.ip_network(args[0], strict=False)
    if net.num_addresses > 1024:
        sys.exit("Network too large; give a /22 or smaller.")
    ports = BAND if "--band" in sys.argv else (49155,)
    hosts = list(net.hosts()) or [net.network_address]
    found = sweep(hosts, ports)
    if not found:
        print(f"No host on {net} answered a DTLS ClientHello on UDP {', '.join(map(str, ports))}.")
        return
    for ip in sorted(found, key=ipaddress.ip_address):
        device = coap_get(ip, ["oic", "d"])
        platform = coap_get(ip, ["oic", "p"])
        name = text_after(device, b"an")
        firmware = text_after(platform, b"dmnfv")
        print(f"{ip}  DTLS on UDP {found[ip]}  {name or 'unknown device'}  firmware {firmware or 'not reported'}"
              + ("" if device else "  (no plaintext identity; a firewall may be dropping the reply)"))
    print("\nWait a minute before setting a unit up.")


if __name__ == "__main__":
    main()
