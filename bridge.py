#!/usr/bin/env python3
"""Samsung ARTIK051 room A/C (heat pump) to Home Assistant, over the LAN only.

One DTLS-CoAP session per unit (smartthings-local), one MQTT connection, Home Assistant
MQTT discovery. Each unit becomes one climate entity. Reads only /device/0. Writes only
power, mode, setpoint, fan and swing.

  bridge.py --dry-run   read each unit once and print what would be published; no MQTT
  bridge.py             run; needs mqtt.env with MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PASS

Config (units.json, mqtt.env, certs/) is read from $SAMSUNG_AC_HOME, default: this directory.
"""
import json, logging, os, queue, sys, threading, time
from pathlib import Path
import cbor2
from smartthings_local.protocol.auth import FragmentingCertificateAuth
from smartthings_local.protocol.dtls_session import DtlsCoapSession
from smartthings_local.protocol.dtls_probe import probe_dtls_ports

HOME = Path(os.environ.get("SAMSUNG_AC_HOME") or Path(__file__).resolve().parent)
CERT, KEY = HOME / "certs/client.pem", HOME / "certs/client.key"
POLL_S = 15            # state refresh
SETTLE_S = 5           # wait after a write before reading back
BACKOFF_S = (60, 120, 300)   # a failed handshake can knock a unit off Wi-Fi; never retry fast
PORTS = (5684, *range(49152, 49161))
V = "x.com.samsung.da."

MODE = {"Heat": "heat", "Cool": "cool", "Dry": "dry", "Wind": "fan_only", "Auto": "auto"}
FAN = {"0": "auto", "1": "low", "2": "medium", "3": "high", "4": "turbo"}
SWING = {"Fix": "off", "All": "both", "Up_And_Low": "vertical", "Left_And_Right": "horizontal"}
inv = lambda d: {v: k for k, v in d.items()}
log = logging.getLogger("samsung-ac")


def parse(tree):
    """/device/0 collection -> flat state dict in HA terms."""
    r = {e["href"]: e.get("rep") or {} for e in tree if isinstance(e, dict) and "href" in e}
    on = r.get("/power/vs/0", {}).get(V + "power") == "On"
    modes = r.get("/mode/vs/0", {}).get(V + "modes") or [None]
    info = r.get("/information/vs/0", {})
    return {
        "mode": MODE.get(modes[0], "off") if on else "off",
        "device_mode": modes[0],
        "supported_modes": [MODE[m] for m in r.get("/mode/vs/0", {}).get(V + "supportedModes", []) if m in MODE],
        "target": r.get("/temperature/desired/0", {}).get("temperature"),
        "current": r.get("/temperature/current/0", {}).get("temperature"),
        "unit": r.get("/temperature/desired/0", {}).get("units", "F"),
        "range": r.get("/temperature/desired/0", {}).get("range", [47, 86]),
        "fan": FAN.get(r.get("/wind/strength/vs/0", {}).get(V + "modes")),
        "swing": SWING.get(r.get("/wind/direction/vs/0", {}).get(V + "modes")),
        "model": info.get(V + "description"),
    }


class Unit:
    def __init__(self, cfg, publish):
        self.host, self.name = cfg["host"], cfg["name"]
        self.port = cfg.get("port", 49155)
        self.uid = "samsung_ac_" + self.host.replace(".", "_")
        self.base = f"samsung_ac/{self.uid}"
        self.publish, self.cmds, self.sess, self.state = publish, queue.Queue(), None, None
        self.announced = False
        self.fails = 0

    # -- session ---------------------------------------------------------
    def connect(self):
        # Connect straight to the last known port. A ClientHello probe sent just before the handshake
        # collided with it in testing. Probe only after a failure, then let the unit settle.
        if self.fails:
            probe = probe_dtls_ports(self.host, PORTS, preferred_port=self.port)
            if not probe.selected_port:
                raise ConnectionError(f"no DTLS answer from {self.host} ({probe.outcome})")
            self.port = probe.selected_port
            time.sleep(15)
        port = self.port
        auth = FragmentingCertificateAuth.from_files(str(CERT), str(KEY))
        self.sess = DtlsCoapSession(self.host, port, auth=auth, on_notification=lambda *a: None)
        self.sess.connect()
        self.sess.start_reader()

    def drop(self):
        if self.sess:
            try: self.sess.close()
            except Exception: pass
        self.sess = None

    def read(self):
        code, body = self.sess.get(["device", "0"])
        if code != 0x45:
            raise IOError(f"GET /device/0 -> {code >> 5}.{code & 31:02d}")
        self.state = parse(cbor2.loads(body))
        return self.state

    def post(self, path, body):
        code, _ = self.sess.post(path, cbor2.dumps(body))
        ok = code == 0x44
        (log.info if ok else log.warning)("%s POST /%s %s -> %d.%02d", self.host, "/".join(path), body, code >> 5, code & 31)
        return ok

    # -- commands from HA -------------------------------------------------
    def apply(self, kind, value):
        st = self.state or {}
        if kind == "mode":
            if value == "off":
                return st.get("mode") == "off" or self.post(["power", "vs", "0"], {V + "power": "Off"})
            dev = inv(MODE).get(value)
            if dev is None or value not in st.get("supported_modes", []):
                log.warning("%s: mode %r not supported", self.host, value); return False
            ok = True
            if st.get("device_mode") != dev:      # this firmware answers 4.00 if the mode is already set
                ok = self.post(["mode", "vs", "0"], {V + "modes": [dev]})
            if st.get("mode") == "off":
                ok = self.post(["power", "vs", "0"], {V + "power": "On"}) and ok
            return ok
        if kind == "temperature":
            lo, hi = st.get("range", [47, 86])
            t = int(round(float(value)))
            if not lo <= t <= hi:
                log.warning("%s: setpoint %s outside %s-%s", self.host, t, lo, hi); return False
            return self.post(["temperature", "desired", "0"], {"temperature": t})
        if kind == "fan" and value in inv(FAN):
            return self.post(["wind", "strength", "vs", "0"], {V + "modes": inv(FAN)[value]})
        if kind == "swing" and value in inv(SWING):
            return self.post(["wind", "direction", "vs", "0"], {V + "modes": inv(SWING)[value]})
        log.warning("%s: ignoring %s=%r", self.host, kind, value)
        return False

    # -- HA discovery -----------------------------------------------------
    def discovery(self):
        st, b = self.state, self.base
        tpl = lambda k: "{{ value_json.%s }}" % k
        return f"homeassistant/climate/{self.uid}/config", {
            "name": None, "unique_id": self.uid,
            "device": {"identifiers": [self.uid], "name": self.name, "manufacturer": "Samsung", "model": st.get("model")},
            "availability_topic": f"{b}/availability",
            "modes": ["off", *st["supported_modes"]],
            "mode_state_topic": f"{b}/state", "mode_state_template": tpl("mode"), "mode_command_topic": f"{b}/set/mode",
            "temperature_state_topic": f"{b}/state", "temperature_state_template": tpl("target"),
            "temperature_command_topic": f"{b}/set/temperature",
            "current_temperature_topic": f"{b}/state", "current_temperature_template": tpl("current"),
            "fan_modes": list(FAN.values()), "fan_mode_state_topic": f"{b}/state", "fan_mode_state_template": tpl("fan"),
            "fan_mode_command_topic": f"{b}/set/fan",
            "swing_modes": list(SWING.values()), "swing_mode_state_topic": f"{b}/state", "swing_mode_state_template": tpl("swing"),
            "swing_mode_command_topic": f"{b}/set/swing",
            "temperature_unit": st["unit"], "min_temp": st["range"][0], "max_temp": st["range"][1], "temp_step": 1, "precision": 1.0,
        }

    def push_state(self):
        if not self.announced:
            topic, cfg = self.discovery()
            self.publish(topic, json.dumps(cfg), retain=True)
            self.announced = True
        keep = ("mode", "target", "current", "fan", "swing")
        self.publish(f"{self.base}/state", json.dumps({k: self.state[k] for k in keep}), retain=True)
        self.publish(f"{self.base}/availability", "online", retain=True)

    # -- main loop --------------------------------------------------------
    def run(self):
        while True:
            try:
                if not self.sess:
                    self.connect()
                    log.info("%s connected on %s", self.host, self.port)
                self.read(); self.push_state(); self.fails = 0
                try:
                    kind, value = self.cmds.get(timeout=POLL_S)
                except queue.Empty:
                    continue
                self.apply(kind, value)
                while not self.cmds.empty():           # coalesce a burst (HA sends mode + temp together)
                    self.apply(*self.cmds.get_nowait())
                time.sleep(SETTLE_S)
            except Exception as e:
                self.drop()
                wait = BACKOFF_S[min(self.fails, len(BACKOFF_S) - 1)]; self.fails += 1
                log.warning("%s: %s: %s; retry in %ss", self.host, type(e).__name__, e, wait)
                self.publish(f"{self.base}/availability", "offline", retain=True)
                time.sleep(wait)


def load_env(path):
    env = dict(os.environ)
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1); env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    units_cfg = json.loads((HOME / "units.json").read_text())
    if "--dry-run" in sys.argv:
        for cfg in units_cfg:
            u = Unit(cfg, lambda t, p, retain=False: print(f"  PUB {t} {p}"))
            try:
                u.connect(); u.read(); print(f"{u.host} port {u.port}"); u.push_state()
            finally:
                u.drop()
        return
    import paho.mqtt.client as mqtt
    env = load_env(HOME / "mqtt.env")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="samsung-ac-bridge")
    client.username_pw_set(env["MQTT_USER"], env["MQTT_PASS"])
    units = {}
    def publish(topic, payload, retain=False):
        client.publish(topic, payload, qos=1, retain=retain)
    for cfg in units_cfg:
        u = Unit(cfg, publish); units[u.uid] = u
        client.will_set(f"{u.base}/availability", "offline", retain=True)   # last unit wins; others go offline via HA expiry on restart
    def on_connect(c, ud, flags, rc, props=None):
        log.info("mqtt connected: %s", rc)
        c.subscribe("samsung_ac/+/set/+", qos=1)
        for u in units.values(): u.announced = False
    def on_message(c, ud, msg):
        _, uid, _, kind = msg.topic.split("/")
        if uid in units: units[uid].cmds.put((kind, msg.payload.decode()))
    client.on_connect, client.on_message = on_connect, on_message
    client.connect(env["MQTT_HOST"], int(env.get("MQTT_PORT", "1883")), keepalive=60)
    client.loop_start()
    threads = [threading.Thread(target=u.run, daemon=True, name=u.host) for u in units.values()]
    for t in threads: t.start()
    for t in threads: t.join()


if __name__ == "__main__":
    main()
