"""One process-wide lock so inbox syncs (scheduled, Sync Now, catch-up) and
backup restores never overlap.

Non-blocking by design: callers either get the lock or report "busy".
"""
from __future__ import annotations

import threading

_lock = threading.Lock()


def try_acquire() -> bool:
    return _lock.acquire(blocking=False)


def release() -> None:
    _lock.release()


def is_held() -> bool:
    return _lock.locked()
