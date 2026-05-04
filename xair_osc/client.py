"""High-level XAirClient — UDP socket, send/recv loop, discovery, command issue.

Threading model: one background thread per client, owning the socket.
Subscriptions and discovery broadcasts are time-driven inside the loop.
Inbound packets dispatch to handlers registered by OSC address prefix.
"""
import logging
import socket
import struct
import threading
import time
from typing import Callable, Optional

from pythonosc import osc_message_builder

from . import protocol

logger = logging.getLogger('xair_osc.client')

XAIR_DEFAULT_PORT = 10024
X32_DEFAULT_PORT = 10023
DEFAULT_RENEW_INTERVAL_S = 5.0
DEFAULT_DISCOVERY_INTERVAL_S = 10.0


def detect_broadcast_targets() -> tuple:
    """Return broadcast addresses for all up IPv4 interfaces, plus the
    limited broadcast 255.255.255.255.

    Linux-only — uses the SIOCGIFBRDADDR ioctl. On other platforms
    (macOS, Windows) or on failure, returns just ('255.255.255.255',).

    Why this exists: on a multi-homed host (e.g. a Pi with eth0 on the
    mixer/DMX subnet and wlan0 on a regular LAN), sending the limited
    broadcast 255.255.255.255 alone routes only via the default-route
    interface — it never reaches the other subnets. Sending to each
    interface's directed broadcast covers all locally-connected
    subnets, which is what /xinfo discovery needs to actually find the
    mixer when it's on the non-default-route subnet.
    """
    targets = {'255.255.255.255'}
    try:
        import fcntl   # Linux-only
        SIOCGIFBRDADDR = 0x8919
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            for _, name in socket.if_nameindex():
                if name == 'lo':
                    continue
                try:
                    ifreq = struct.pack('256s', name.encode()[:15])
                    res = fcntl.ioctl(s.fileno(), SIOCGIFBRDADDR, ifreq)
                    addr = socket.inet_ntoa(res[20:24])
                    if addr not in ('0.0.0.0', '255.255.255.255'):
                        targets.add(addr)
                except OSError:
                    continue
        finally:
            s.close()
    except Exception:
        pass
    return tuple(sorted(targets))


class XAirClient:
    """UDP client for the X-Air / X32 OSC dialect.

    Caller responsibilities:
    - Provide host (IP) or rely on /xinfo broadcast discovery.
    - Register inbound packet handlers via add_handler(address_prefix, fn).
    - Call start() to spawn the receive thread; stop() to tear down.

    Auto-discovery: if the configured host stops responding (or was
    never set), the client periodically broadcasts /xinfo. On reply,
    self.host is updated and any active subscriptions re-issue on the
    next renew tick.
    """
    def __init__(self,
                 host: Optional[str] = None,
                 port: int = XAIR_DEFAULT_PORT,
                 broadcast_targets: Optional[tuple] = None,
                 renew_interval_s: float = DEFAULT_RENEW_INTERVAL_S,
                 discovery_interval_s: float = DEFAULT_DISCOVERY_INTERVAL_S):
        self.host = host
        self.port = port
        if broadcast_targets is None:
            broadcast_targets = detect_broadcast_targets()
        self.broadcast_targets = tuple(broadcast_targets)
        self._renew_interval = renew_interval_s
        self._discovery_interval = discovery_interval_s

        self._sock: Optional[socket.socket] = None
        self._lock = threading.Lock()
        self._stop = False
        self._thread: Optional[threading.Thread] = None

        self._subscriptions: dict = {}
        self._handlers: list = []

        self._last_packet_t: Optional[float] = None
        self._connected = False
        self._error: Optional[str] = None
        self._on_xinfo_callback: Optional[Callable] = None

    def set_host(self, host: str) -> None:
        with self._lock:
            self.host = host
            self._connected = False

    def add_handler(self, address_prefix, fn: Callable) -> None:
        """Register a handler called with (data, src_addr_tuple) on every
        inbound packet whose OSC address starts with address_prefix."""
        if isinstance(address_prefix, str):
            address_prefix = address_prefix.encode('ascii')
        self._handlers.append((address_prefix, fn))

    def set_xinfo_callback(self, fn: Callable) -> None:
        """Called with the parsed xinfo dict on every successful /xinfo reply."""
        self._on_xinfo_callback = fn

    def subscribe_meters(self, stream_path: str) -> None:
        """Register a meter stream subscription. Renewed automatically
        every renew_interval_s while the client is running."""
        self._subscriptions[stream_path] = True

    def send_command(self, address: str, *args) -> None:
        """Send an arbitrary OSC command. Args are auto-typed by python-osc.
        Use as an escape hatch for OSC paths the package doesn't yet have
        typed builders for."""
        with self._lock:
            sock = self._sock
            host = self.host
        if sock is None or host is None:
            return
        msg = osc_message_builder.OscMessageBuilder(address=address)
        for a in args:
            msg.add_arg(a)
        try:
            sock.sendto(msg.build().dgram, (host, self.port))
        except OSError as e:
            logger.warning('send_command(%s) failed: %s', address, e)

    def send_raw(self, packet: bytes) -> None:
        """Send a pre-built packet (e.g. from xair_osc.protocol.build_*) to
        the configured host."""
        with self._lock:
            sock = self._sock
            host = self.host
        if sock is None or host is None:
            return
        try:
            sock.sendto(packet, (host, self.port))
        except OSError as e:
            logger.warning('send_raw failed: %s', e)

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(('', 0))
        sock.settimeout(0.5)
        with self._lock:
            self._sock = sock
        self._stop = False
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name='xair-osc')
        self._thread.start()
        logger.info('XAirClient bound to local port %d, broadcast targets: %s',
                    sock.getsockname()[1], list(self.broadcast_targets))

    def stop(self) -> None:
        self._stop = True

    def _run(self) -> None:
        last_renew = 0.0
        last_discovery = 0.0
        while not self._stop:
            now = time.monotonic()
            if now - last_renew > self._renew_interval:
                self._renew_subscriptions()
                last_renew = now
            never_received = self._last_packet_t is None
            stalled = (self._last_packet_t is not None
                       and now - self._last_packet_t > 3.0 * self._renew_interval)
            need_discovery = never_received or stalled or self.host is None
            if need_discovery and now - last_discovery > self._discovery_interval:
                self._broadcast_xinfo()
                last_discovery = now
            try:
                with self._lock:
                    sock = self._sock
                if sock is None:
                    break
                data, src = sock.recvfrom(4096)
            except socket.timeout:
                if stalled and self._connected:
                    self._connected = False
                continue
            except Exception:
                logger.exception('XAirClient recv error')
                continue
            self._dispatch(data, src)

    def _dispatch(self, data: bytes, src: tuple) -> None:
        self._last_packet_t = time.monotonic()
        self._connected = True
        self._error = None
        if data.startswith(b'/xinfo'):
            info = protocol.parse_xinfo(data)
            if info:
                if info['ip'] != self.host:
                    logger.info('XAirClient host adopted from /xinfo: %s -> %s (%s, %s, %s)',
                                self.host, info['ip'], info['name'],
                                info['model'], info['firmware'])
                    with self._lock:
                        self.host = info['ip']
                if self._on_xinfo_callback:
                    try:
                        self._on_xinfo_callback(info)
                    except Exception:
                        logger.exception('xinfo callback failed')
        for prefix, fn in self._handlers:
            if data.startswith(prefix):
                try:
                    fn(data, src)
                except Exception:
                    logger.exception('handler %r failed', prefix)

    def _renew_subscriptions(self) -> None:
        with self._lock:
            sock = self._sock
            host = self.host
        if sock is None or host is None:
            return
        for stream_path in list(self._subscriptions.keys()):
            try:
                sock.sendto(protocol.build_subscribe(stream_path), (host, self.port))
            except OSError as e:
                logger.warning('subscribe(%s) failed: %s', stream_path, e)

    def _broadcast_xinfo(self) -> None:
        with self._lock:
            sock = self._sock
        if sock is None:
            return
        packet = protocol.build_xinfo()
        for target in self.broadcast_targets:
            try:
                sock.sendto(packet, (target, self.port))
            except OSError:
                pass

    def is_connected(self) -> bool:
        return self._connected

    def last_packet_age_ms(self) -> Optional[int]:
        if self._last_packet_t is None:
            return None
        return int((time.monotonic() - self._last_packet_t) * 1000)
