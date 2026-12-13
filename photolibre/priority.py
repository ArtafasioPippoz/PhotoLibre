"""Lavori in secondo piano che non devono rallentare la finestra."""
from __future__ import annotations

import ctypes
import sys

_QOS_UTILITY = 0x11  # <sys/qos.h>: lavoro lungo, con avanzamento, che può aspettare


def lower() -> None:
    """Abbassa la priorità del thread che la chiama: su Mac la finestra passa davanti
    ad analisi e importazioni. Altrove (o se non riesce) non fa nulla."""
    if sys.platform != "darwin":
        return
    try:
        ctypes.CDLL(None).pthread_set_qos_class_self_np(_QOS_UTILITY, 0)
    except (OSError, AttributeError):
        pass
