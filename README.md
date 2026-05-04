# xair-osc

OSC client for the Behringer X-Air (X18 / XR18 / XR16 / XR12) and X32 / M32 family of digital mixers.

Designed to be the protocol layer for higher-level applications that want to read meters, control faders, recall scenes, etc., over the mixer's network port.

## Status — early alpha

`v0.1.0` covers:

- UDP transport (`XAirClient`).
- Auto-discovery via `/xinfo` broadcast.
- Meter subscription with auto-renew (`MeterSubscriber`) — verified live against XR18 firmware 1.17.1.
- Pure packet builders/parsers (`xair_osc.protocol`) — unit-testable, no I/O.
- Generic `XAirClient.send_command(address, *args)` escape hatch for arbitrary OSC paths.

Not yet:

- Typed builders for fader / mute / scene recall / USB-Sends routing — coming in `v0.2.0` once verified against live hardware.
- Beat / onset detection — project-specific orchestration belongs in callers, not here.

## Install

```bash
pip install git+ssh://git@github.com/notameadow/xair-osc.git
```

For editable / development install:

```bash
pip install -e git+ssh://git@github.com/notameadow/xair-osc.git#egg=xair-osc
```

Requires Python 3.9+ and `python-osc`.

## Quick start — meters

```python
from xair_osc import XAirClient, MeterSubscriber

client = XAirClient(host='192.168.10.125')   # X18 IP, or None to auto-discover
sub = MeterSubscriber(client, stream='/meters/1', max_channels=16)

client.start()
sub.attach()

# In your loop:
levels = sub.get_levels()    # list of 16 floats in [0, 1]
```

## Quick start — sending arbitrary OSC

```python
client = XAirClient(host='192.168.10.125')
client.start()

# Mute channel 1 (X-Air OSC path; verify against X32-OSC.pdf for your firmware):
client.send_command('/ch/01/mix/on', 0)
```

## Protocol notes

### Network

| Family | Port |
| --- | --- |
| X-Air (X18 / XR18 / XR16 / XR12) | UDP 10024 |
| X32 / M32 | UDP 10023 |

For X32 / M32, pass `port=X32_DEFAULT_PORT`.

### Meter packets

X-Air `/meters/N` packets carry a big-endian length prefix followed by a little-endian uint32 channel count and N x little-endian **int16** per-channel values. Each int16 is `dBFS x 256`. Decoded value:

```
db = int16 / 256
db = clamp(db, -80, 0)
linear = 10 ** (db / 20)
```

Several public references describe meters as float32. **This is wrong for X-Air** — float interpretation produces nonsense values like -1e29. Always int16-LE.

### Meter streams (XR18 firmware 1.17.1, verified live)

| Stream | Channel count | Use |
| --- | --- | --- |
| `/meters/0` | 8 | NOT input meters — appears to encode bus / USB-out flags. Don't use. |
| `/meters/1` | 40 | First 16 are input channel meters (post-EQ). **Use these.** |
| `/meters/2` | 40 | Bus / aux / main meters. |

Other indices: see Patrick-Gilles Maillot's *X32-OSC.pdf* — the canonical reference document for the X32 / X-Air OSC dialect.

### Subscription mechanics

Send `/meters [s, "/meters/N"]` to the mixer. Subscriptions expire at ~10 s; renew every 5 s. `MeterSubscriber` does this for you.

## Licence

MIT. See `LICENSE`.
