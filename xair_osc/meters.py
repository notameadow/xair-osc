"""MeterSubscriber — subscriber for a single /meters/N stream.

Wraps an XAirClient with packet parsing, peak hold, and a thread-safe
accessor surface. The non-onset-specific bits of what was the
OscMeterMonitor class in rpi-lighting.
"""
import logging
import threading
import time
from collections import deque
from typing import Callable, Optional

from .client import XAirClient
from . import protocol

logger = logging.getLogger('xair_osc.meters')

DEFAULT_PEAK_DECAY = 0.85    # ~30 dB/s decay at 20 Hz packet rate
DEFAULT_HISTORY_LEN = 100    # ~5 s ring at 20 Hz


class MeterSubscriber:
    """Subscribe to one /meters/N stream and expose peak-hold levels.

    Usage:
        client = XAirClient(host='192.168.10.125')
        sub = MeterSubscriber(client, stream='/meters/1', max_channels=16)
        client.start()
        sub.attach()
        ...
        levels = sub.get_levels()    # list[float] in [0, 1]

    Stream selection:
    - X18 / XR18: '/meters/1' first 16 entries are post-EQ input meters.
    - X32 / M32: layout differs; consult X32-OSC.pdf.
    """
    def __init__(self,
                 client: XAirClient,
                 stream: str = '/meters/1',
                 max_channels: int = 16,
                 peak_decay: float = DEFAULT_PEAK_DECAY,
                 history_len: int = DEFAULT_HISTORY_LEN):
        self._client = client
        self._stream = stream
        self._max_channels = max_channels
        self._peak_decay = peak_decay
        self._lock = threading.Lock()
        self._peaks = [0.0] * max_channels
        self._peak_hold = [0.0] * max_channels
        self._history = [deque([0.0] * history_len, maxlen=history_len)
                         for _ in range(max_channels)]
        self._last_packet_t: Optional[float] = None
        self._on_packet_callback: Optional[Callable] = None
        self._attached = False

    def attach(self) -> None:
        """Register handler + subscription with the client. Idempotent."""
        if self._attached:
            return
        self._client.add_handler(self._stream.encode('ascii'), self._on_packet)
        self._client.subscribe_meters(self._stream)
        self._attached = True

    def set_packet_callback(self, fn: Optional[Callable]) -> None:
        """Called with the raw post-peak-hold level list on every packet.

        Used by callers that want to inspect peaks as they arrive without
        polling — e.g. lighting onset detection. fn signature:
            (levels: list[float]) -> None
        """
        self._on_packet_callback = fn

    def _on_packet(self, data: bytes, src: tuple) -> None:
        levels = protocol.parse_meters_blob(data, max_channels=self._max_channels)
        if levels is None:
            return
        if len(levels) < self._max_channels:
            levels = levels + [0.0] * (self._max_channels - len(levels))
        else:
            levels = levels[:self._max_channels]
        now = time.monotonic()
        with self._lock:
            self._last_packet_t = now
            for i in range(self._max_channels):
                self._peak_hold[i] = max(self._peak_hold[i] * self._peak_decay,
                                         levels[i])
                self._peaks[i] = self._peak_hold[i]
                self._history[i].append(self._peak_hold[i])
        cb = self._on_packet_callback
        if cb is not None:
            try:
                cb(levels)
            except Exception:
                logger.exception('MeterSubscriber packet callback failed')

    def get_levels(self) -> list:
        with self._lock:
            return list(self._peaks)

    def get_history(self, channel: int) -> list:
        if not (0 <= channel < self._max_channels):
            return []
        with self._lock:
            return list(self._history[channel])

    def get_status(self) -> dict:
        if self._last_packet_t is None:
            age_ms = None
        else:
            age_ms = int((time.monotonic() - self._last_packet_t) * 1000)
        return {
            'stream': self._stream,
            'channels': self._max_channels,
            'last_packet_age_ms': age_ms,
            'connected': self._client.is_connected() and age_ms is not None,
        }
