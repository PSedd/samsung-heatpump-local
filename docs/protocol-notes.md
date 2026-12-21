# Protocol notes

Observations from three Samsung indoor units, December 2026. Where something was seen once, it says so.

## The units

| | |
|---|---|
| OCF device type | `oic.d.airconditioner`, name "Samsung Room A/C" |
| Wi-Fi module | ARTIK051, model string `ARTIK051_PRAC_20K` |
| Firmware | `ARTIK051_PRAC_20K_11230524` (one unit), `ARTIK051_PRAC_20K_11230313` (two units) |
| Vendor ID | `DA-AC-RAC-000003` |
| OS and platform | TizenRT 1.0, DAWIT 2.0 |

## Finding a unit

The units had none of the checked TCP ports open. That includes 8888, the port older Samsung appliances use for a token-based HTTPS interface.

UDP 5683 answers plaintext CoAP without credentials for `/oic/res`, `/oic/d` and `/oic/p`. The replies came from a different source port than the one addressed (49154 here). A stateful firewall between VLANs drops those replies and the unit looks silent. Sending any datagram to the reply port from the same socket first opens the return path.

UDP 49155 answers a DTLS 1.2 ClientHello with a HelloVerifyRequest. The unit doesn't keep state for that exchange, which makes it the safest way to check that one is there. The smartthings-local documentation says the port is assigned by the appliance and can differ between units.

## Authentication

The unit presents a certificate with subject `CN=OCF Device: Appliance PUF (...)`, issued by `Samsung Electronics OCF HA Device SubCA v1`, and asks for a client certificate.

`GET /oic/sec/acl` over an authenticated session shows why the certificate works. The access list has an entry granting permission 31 (create, read, update, delete, notify) on all resources to the subject UUID `ab0b0ac4-aae9-4958-a04d-8ec36fe1b2f9`. smartthings-local documents this as a Samsung cloud service identity and includes it as a constant. Anonymous clients get read access to `/oic/res`, `/oic/d` and `/oic/p` only.

A self-signed RSA-2048 certificate with that UUID in the subject (`OU=uuid:<UUID>`, `CN=urn:uuid:<UUID>`) and in the subject alternative names was accepted by all three units. `tools/mint_cert.sh` creates one.

A certificate built with Python's `cryptography` library, identical except that it had no extension for the subject key identifier, failed twice. Adding the extension made it the same size as the OpenSSL one (1115 bytes in DER) and it worked on the next attempt. Whether the extension or the size matters was not established.

## Handshake behaviour

With smartthings-local's standard `CertificateAuth`, two units completed the handshake. The third timed out and stopped answering pings for about 35 seconds.

With `FragmentingCertificateAuth`, which offers `max_fragment_length` 1024, the third unit completed the handshake and kept answering pings. All later sessions used it on all three units.

A hand-built client using `openssl s_client -dtls1_2` did not work, and the reason was not found:

- With `-maxfraglen 1024` the unit sent a 1341-byte Certificate record and OpenSSL rejected it as longer than the negotiated limit.
- With `-maxfraglen 2048` the unit sent its whole flight, received the client's Certificate, ClientKeyExchange, CertificateVerify and Finished, and answered with a fatal `handshake_failure` alert. The result was the same with a self-signed certificate and with one signed by the public AC14K_M intermediate.

An aborted handshake left the unit silent for several seconds afterwards.

A stateless ClientHello probe sent immediately before a real handshake also caused failures: two of four attempts, with the unit off Wi-Fi for up to a minute afterwards. Connecting directly, with ten seconds or more since the previous session closed, did not fail in about ten attempts.

## State

`GET /oic/res` over DTLS lists 15 links, and none of them contain operating state. They are security and file-transfer resources plus the Wi-Fi provisioning set.

`GET /device/0` returns a collection of 26 resources, each with an `href` and a `rep`. The ones the bridge uses:

| Resource | Fields | Example |
|---|---|---|
| `/power/vs/0` | `x.com.samsung.da.power` | `"On"`, `"Off"` |
| `/mode/vs/0` | `x.com.samsung.da.modes`, `supportedModes`, `options` | `["Heat"]` of `Cool`, `Dry`, `Wind`, `Auto`, `Heat` |
| `/temperature/desired/0` | `temperature`, `units`, `range` | `70.0`, `"F"`, `[47.0, 86.0]` |
| `/temperature/current/0` | `temperature`, `units` | `69.0`, `"F"` |
| `/wind/strength/vs/0` | `x.com.samsung.da.modes`, `modesName` | `"0"` to `"4"`, named Auto, Low, Mid, High, Turbo |
| `/wind/direction/vs/0` | `x.com.samsung.da.modes` | `Fix`, `All`, `Up_And_Low`, `Left_And_Right` |
| `/information/vs/0` | `description`, version items | `ARTIK051_PRAC_20K` |

Also present and not used by the bridge: `/temperatures/vs/0` (vendor copy of both temperatures), `/energy/consumption/vs/0` (instantaneous W and cumulative Wh), `/filter/airdustfilter/vs/0`, `/mode/convenient/vs/0` (Off, Sleep, Speed, Nano, NanoSleep), `/option/airpurify/vs/0`, `/option/autoclean/vs/0`, `/humidity/vs/0`, `/sensors/vs/0`, `/alarms/vs/0`, `/configuration/vs/0`, `/diagnosis/vs/0`.

`/mode/vs/0` has an `options` list with entries such as `OutdoorTemp_51`, `Light_On`, `Volume_Mute` and `ModePermit_HeatOnly`. Their meaning was not investigated.

## Field findings

Comparing the three units against each other separated real readings from placeholders.

| Field | Finding |
|---|---|
| `/energy/consumption/vs/0` | `cumulativePower` was identical on all three units and `instantaneousPower` matched too. These units share one outdoor unit, so this is system energy and not per indoor unit |
| `/filter/airdustfilter/vs/0` `filterUsage` | A percentage of `filterCapacity` (700 hours). The unit at 100 reported `filterStatus` `wash` and a `FilterAlarm` entry in `/alarms/vs/0` with state `Created`. The other two read 26 and `normal` |
| `/humidity/vs/0` | `humidity` read 0 on all three. `fivepercentHumidity` read 27, 28 and 30, which is believable indoor relative humidity in winter |
| `/sensors/vs/0` | Dust, fine dust, odour and clean level read 0 on all three. Probably not fitted on these models |
| `/alarms/vs/0` | Two entries, a device error code and a filter alarm. `ErrorCode_OFF` on all three |
| `/mode/vs/0` option `CoolCapa` and `WarmCapa` | Differ by indoor unit size: 26 and 32 on the two smaller units, 44 and 56 on the larger one |
| `/mode/vs/0` option `OutdoorTemp` | Read 50 and 51 while the outdoor temperature was about 19 F. Not a plain Fahrenheit or Celsius reading. Scale unknown |
| `/mode/vs/0` option `DurationOn` | 0 on the unit that was off, and rising on the two that were on. Unit unknown |
| `/diagnosis/vs/0` | `diagnosisStart` read `Ready`. Writing to it was not tried |

## History file

`GET /file/list/vs/0` names two files, `/opt/data/energy.db` and `/opt/data/hass.db`. `GET /file/transfer/vs/0` returns one item named `/mnt/usage.db` with a binary `blob` of 2172 bytes.

The blob decodes as 181 records of three little-endian unsigned 32-bit integers:

| Offset | Meaning |
|---|---|
| 0 | Unix timestamp. Records are about a day apart. The file covers roughly six months |
| 4 | Cumulative energy in Wh. The latest value was the same on all three units and close to the live `cumulativePower`, so it is the shared system total |
| 8 | A per-unit counter. It rose by about 240 per day on a unit that was powered on all day and did not move on a unit that was off, which fits powered-on time in tenths of an hour |

The third column is an inference from those increments. Daily energy for the system and daily on-time for each indoor unit both come from subtracting consecutive records.

On one day in the sample the energy total didn't change while a unit's on-time advanced by a full day. The cause is unknown.

## Writes

Payloads are CBOR, sent with POST. A successful write returns 2.04.

| Action | Resource | Body | Tested |
|---|---|---|---|
| Setpoint | `/temperature/desired/0` | `{"temperature": 71}` | Yes, on one unit. 2.04, and a read six seconds later returned 71 |
| Power | `/power/vs/0` | `{"x.com.samsung.da.power": "On"}` | Yes, on one unit, on and off. Read back both times |
| Mode | `/mode/vs/0` | `{"x.com.samsung.da.modes": ["Heat"]}` | No |
| Fan | `/wind/strength/vs/0` | `{"x.com.samsung.da.modes": "1"}` | Yes, on one unit while powered on. While powered off the write was accepted and the value did not change |
| Swing | `/wind/direction/vs/0` | `{"x.com.samsung.da.modes": "All"}` | No |
| Display light off | `/mode/vs/0` | `{"x.com.samsung.da.options": ["Light_On"]}` | Yes, on one unit. The display went dark and the token read back as `Light_On` |
| Display light on | `/mode/vs/0` | `{"x.com.samsung.da.options": ["Light_Off"]}` | Yes, on one unit. The token read back as `Light_Off` |

The untested formats are the ones LocalThings sends for this device type. A LocalThings issue reports that this firmware answers 4.00 when asked to set the mode it is already in, so the bridge skips that write.

The setpoint test was done with the unit powered off.

The display light token is inverted: `Light_Off` is reported while the display is lit and `Light_On` while it is dark. The write sends that one token and the unit keeps its other options. LocalThings notes that this firmware reverts a write of the whole options list.

## Resources to leave alone

`GET /sec/accesspointlist` timed out, and the unit stopped answering pings shortly after. It was read once, so the link is not proven. There is no reason to read it, or `/EasySetupResURI`, `/WiFiConfResURI`, `/CoapCloudConfResURI`, or anything under `/oic/sec/` other than the access list.

`/hass/state/vs/0` and `/hass/command/vs/0` appear in the resource list and return 4.04.
