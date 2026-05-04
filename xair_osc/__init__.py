"""xair-osc — OSC client for the Behringer X-Air / X32 / M32 family."""
from .client import (
    XAirClient,
    XAIR_DEFAULT_PORT,
    X32_DEFAULT_PORT,
    detect_broadcast_targets,
)
from .meters import MeterSubscriber
from . import protocol

__all__ = [
    'XAirClient',
    'MeterSubscriber',
    'XAIR_DEFAULT_PORT',
    'X32_DEFAULT_PORT',
    'detect_broadcast_targets',
    'protocol',
]
__version__ = '0.1.1'
