# Setup and status

Control Samsung heat pumps and room air conditioners from Home Assistant over the local network, with no SmartThings account in the path.

Samsung started charging for SmartThings API access on 15 December 2026, and the Home Assistant SmartThings integration stopped working without a paid plan. The indoor units still answer a local protocol on the LAN. This repository has a small Home Assistant integration for that protocol, a standalone MQTT bridge, and the notes taken while getting both to work.

It is a proof of concept. Read the status table before relying on it. Commands on this page are run from the repository root.

## Status

Tested on three indoor units with the ARTIK051_PRAC_20K Wi-Fi module: one on firmware 11230524, two on 11230313.

| What | Result |
|---|---|
| Find the units on the network | Works on all three |
| Authenticated read of full state | Works on all three |
| Read the on-unit history file (daily energy and on-time) | Works on all three; format decoded by inference |
| Change the setpoint | Works on one unit (firmware 11230524): 70 to 71 and back, confirmed by reading it back |
| Power on and off | Works on one unit, sent from Home Assistant and confirmed by reading it back |
| Fan speed | Works on one unit while it is on. A fan command sent while the unit is off is accepted and has no effect |
| Display light | Works on one unit, on and off. Turning it off was confirmed by looking at the unit |
| Mode and swing commands | Untested; the formats are the ones LocalThings uses |
| Home Assistant integration | Installed through the Marketplace on Home Assistant 2026.12.3 and running three units. One unit's first setup attempt failed to connect and a retry a minute later worked |
| MQTT bridge against a real broker | Untested; the bridge has only run in `--dry-run` |
| Running for hours | After the session handling was reworked, one unit was polled for 2 hours: 225 of 225 reads succeeded and the session never dropped. Before the rework, a 4.5 hour run dropped 5 times. Longer runs are untested |
| Units with internet access blocked | Untested |

Other Samsung models may behave differently. Newer Wi-Fi modules use a different certificate scheme that this approach does not cover.

## How it works

Each unit runs an OCF server: CoAP over DTLS on a UDP port, 49155 on the units tested. It accepts a client certificate with one specific UUID in its subject, and its factory access list gives that UUID full control. The units tested did not check who signed the certificate, so a self-signed one is enough.

The integration and the bridge both hold one session per unit and read its state at 15-second intervals. The integration creates the entities directly. `bridge.py` publishes a climate entity through Home Assistant's MQTT discovery and takes commands back over MQTT.

The protocol work is done by the [smartthings-local](https://github.com/QuiteYellow/SmartThings-Local) library. See [protocol-notes.md](protocol-notes.md) for what was observed on the wire.

## Find your units

You need each indoor unit's IP address. Your router's client list may show them. Otherwise, from any computer with Python 3.10 or newer on the same network:

```sh
python3 tools/find_units.py 192.0.2.0/24
```

Replace the network with your own. It runs without installing anything and without credentials. Each unit that answers is listed with its address, name and firmware:

```text
192.0.2.70  DTLS on UDP 49155  Samsung Room A/C  firmware ARTIK051_PRAC_20K_11230524
```

Give each unit a fixed address in your router, then wait a minute before setting it up.

If your unit is not listed, try `--band`, which checks the other ports Samsung appliances use. A unit that still does not answer probably uses a protocol this project does not handle. Please [open an issue](../../../issues/new/choose) with the model so the next person knows.

## Home Assistant integration

The integration is in `custom_components/samsung_heatpump_local`. It needs Home Assistant 2026.11 or newer.

1. In Home Assistant, go to **Settings** > **Marketplace** and select **Add from link**.
2. Enter this repository's GitHub address and add it as an integration. The Marketplace asks you to connect a GitHub account the first time.
3. Install it, then go to **Settings** > **Devices & services** > **Add integration** and choose **Samsung Heat Pump Local**.
4. Enter the unit's IP address and a name. Repeat for each indoor unit.

Setup creates its own client certificate and reads the unit once. If it fails, wait a minute before trying again.

Each unit becomes a device with a climate entity, a humidity sensor, a filter usage sensor and a switch for the display light. Home Assistant must be able to send UDP to the units.

The rest of this page covers the standalone bridge and tools, for setups without Home Assistant or for looking at a unit by hand.

## What you need

- Python 3.11 or newer and `openssl` on a machine on the same network as the units
- An MQTT broker that Home Assistant uses, and a login for it
- The IP address of each unit, from the step above

## Setup

```sh
python3 -m venv venv
venv/bin/pip install -r requirements.txt
sh tools/mint_cert.sh                 # writes certs/client.pem and certs/client.key
venv/bin/python tools/probe.py 192.0.2.70
```

`probe.py` sends one DTLS ClientHello and reports whether the unit answered. If it prints `selected, DTLS on UDP 49155`, read the unit's state:

```sh
venv/bin/python tools/dump_state.py 192.0.2.70
```

That prints each resource the unit reports, with serial numbers removed. If you open an issue about a model that behaves differently, this output is the useful thing to attach.

Then copy `units.example.json` to `units.json` and `mqtt.env.example` to `mqtt.env`, fill them in, and check what the bridge would publish:

```sh
venv/bin/python bridge.py --dry-run
venv/bin/python bridge.py
```

`systemd/samsung-ac-bridge.service` is an example user service.

## The bridge in Home Assistant

One device per unit with one climate entity. It has the modes the unit reports plus off, target and current temperature, fan speed and swing. Home Assistant needs only its MQTT integration.

## Quirks

The display comes back on by itself when a unit is switched off and on, or when its mode changes. Turn it off again afterwards, or automate that in Home Assistant.

A failed or interrupted handshake can make a unit drop off Wi-Fi. During testing two of the three units did this, for between ten and forty seconds each time. The bridge waits at least a minute before reconnecting for that reason.

One unit never completed a normal handshake and dropped off Wi-Fi when asked. It works when the client offers the DTLS `max_fragment_length` extension. The bridge uses smartthings-local's `FragmentingCertificateAuth` for all units for that reason.

Do not probe a unit and then connect straight away. A ClientHello probe sent just before the handshake failed two of four attempts, against none in about ten direct connects. The integration and the bridge connect to the last known port and probe only after a failure. Wait ten seconds or more after running `probe.py`.

Read `/device/0` and nothing else. The units also expose Wi-Fi provisioning resources. Reading `/sec/accesspointlist` timed out and the unit left the network.

Each unit accepts one session at a time, according to the LocalThings documentation. Stop other local integrations for the same unit before starting this one.

Keep the units registered in the SmartThings app. The LocalThings documentation reports that a unit removed from SmartThings erases its Wi-Fi settings the next time it reaches Samsung.

## If your unit doesn't work

Open an issue with the "My unit doesn't work" form. It asks for the model, the firmware and where things went wrong.

The most useful attachment is the diagnostics file. In Home Assistant, open the unit under **Settings** > **Devices & services** > **Samsung Heat Pump Local** and select **Download diagnostics**. It contains what the unit reported, with serial numbers removed. If setup never finished, paste the output of `tools/find_units.py` or `tools/dump_state.py` instead.

Reports of models that work are welcome too. This project has only been tested on one Wi-Fi module.

## Blocking internet access

This has not been tried with these units. The smartthings-local documentation reports that the appliances its authors tested kept answering local reads and writes with no route to Samsung, but stopped sending push notifications. This bridge polls, so it does not depend on them.

## Security

Any host that can send packets to a unit's DTLS port can control it by presenting a certificate with the published UUID. The certificate is not a secret and neither is the method. Put the units on a network segment that only your controller can reach.

Use this on equipment you own.

## Related projects

- [smartthings-local](https://github.com/QuiteYellow/SmartThings-Local) (MIT) is the library this bridge depends on. Its documentation covers the certificate, the handshake problems and many other appliance types.
- [LocalThings](https://github.com/mbillow/localthings) (MIT) is a full Home Assistant integration for Samsung appliances built on the same library. The write formats in `bridge.py` come from its air conditioner mapping. Use it if you want sensors, presets and other appliances.
- [samsung-artik-ac-local](https://github.com/savino/samsung-artik-ac-local) is a Home Assistant integration for the same Wi-Fi module. Not evaluated here.

This project is not affiliated with Samsung.

## License

Apache-2.0. See [LICENSE](../LICENSE).
