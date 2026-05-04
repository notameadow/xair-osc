"""Pure protocol layer for the Behringer X-Air / X32 / M32 OSC dialect.

No socket I/O — this module is import-safe and unit-testable. Network
mechanics live in client.py.

Network facts (constant across releases):
- X18 / XR18 / XR16 / XR12 listen on UDP 10024.
- X32 / M32 listen on UDP 10023.
- All control is OSC-over-UDP. No TCP, no auth.
- Meter subscriptions expire at ~10 s; renew every 5 s.
"""
import struct
from typing import Optional

from pythonosc import osc_message_builder


def build_xinfo() -> bytes:
    """A /xinfo discovery packet. Send to a broadcast address on the mixer's
    UDP port; the mixer replies with its IP / name / model / firmware."""
    return osc_message_builder.OscMessageBuilder(address='/xinfo').build().dgram


def build_subscribe(stream_path: str) -> bytes:
    """A /meters [s, stream_path] subscription packet.

    stream_path examples: '/meters/1' (input channels on X-Air),
    '/meters/2' (bus/aux/main meters). See Patrick-Gilles Maillot's
    X32-OSC.pdf for the full meter-stream catalogue.
    """
    msg = osc_message_builder.OscMessageBuilder(address='/meters')
    msg.add_arg(stream_path, arg_type='s')
    return msg.build().dgram


def parse_xinfo(data: bytes) -> Optional[dict]:
    """Parse a /xinfo reply. Returns {'ip', 'name', 'model', 'firmware'} or None.

    Reply format: '/xinfo' OSC-padded + ',ssss' OSC-padded + four
    NUL-terminated, OSC-padded (4-byte aligned) strings: IP, name,
    model, firmware.
    """
    if not data.startswith(b'/xinfo'):
        return None
    i = data.find(b',ssss')
    if i < 0:
        return None
    payload = data[i + 8:]
    fields = []
    cursor = 0
    for _ in range(4):
        end = payload.find(b'\x00', cursor)
        if end < 0:
            return None
        fields.append(payload[cursor:end].decode('ascii', errors='replace'))
        cursor = (end + 4) & ~3
        if cursor > len(payload):
            cursor = len(payload)
    ip, name, model, firmware = fields
    parts = ip.split('.')
    if len(parts) != 4 or not all(p.isdigit() and 0 <= int(p) <= 255 for p in parts):
        return None
    return {'ip': ip, 'name': name, 'model': model, 'firmware': firmware}


def parse_meters_blob(data: bytes, max_channels: int = 32) -> Optional[list]:
    """Parse a /meters/N reply into linear levels in [0, 1].

    Packet layout:
        '/meters/N' + OSC-pad
        ',b' + OSC-pad
        big-endian uint32 blob_size
        little-endian uint32 N (channel count)
        N x little-endian int16 (dBFS x 256)

    Returns a list of linear amplitudes (0.0 to 1.0), or None on parse
    failure. Decoding: db = int16 / 256, clamped to [-80, 0], linear =
    10 ** (db / 20).

    X-Air emits int16, NOT float32 — public references that say float32
    are wrong for this family and produce nonsense values like -1e29.
    """
    idx = data.find(b',b\x00')
    if idx < 0:
        return None
    size_off = idx + 4
    if size_off + 4 > len(data):
        return None
    try:
        (blob_size,) = struct.unpack_from('>I', data, size_off)
    except struct.error:
        return None
    blob = data[size_off + 4:size_off + 4 + blob_size]
    if len(blob) < 4:
        return None
    try:
        (n_meters,) = struct.unpack_from('<I', blob, 0)
    except struct.error:
        return None
    n_meters = min(n_meters, max_channels)
    if 4 + 2 * n_meters > len(blob):
        return None
    try:
        ints = struct.unpack_from('<' + 'h' * n_meters, blob, 4)
    except struct.error:
        return None
    levels = []
    for raw in ints:
        db = raw / 256.0
        if db < -80.0:
            db = -80.0
        elif db > 0.0:
            db = 0.0
        levels.append(10.0 ** (db / 20.0))
    return levels
