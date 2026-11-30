"""Small in-process security helpers.

Rate limiting here is intentionally lightweight and dependency-free. It is
per-process (each worker tracks its own counters), which is adequate to slow
credential-stuffing on a single-instance deployment. For multi-instance
deployments, back this with Redis or a shared store.
"""

import time
from collections import defaultdict, deque
from threading import Lock

_attempts: dict[str, deque] = defaultdict(deque)
_lock = Lock()
_CLEANUP_THRESHOLD = 5000


def _prune_stale(now: float, window_seconds: int) -> None:
    """Drop buckets whose events have all aged out (bounded memory)."""
    if len(_attempts) < _CLEANUP_THRESHOLD:
        return
    cutoff = now - window_seconds
    stale = [key for key, bucket in _attempts.items() if not bucket or bucket[-1] < cutoff]
    for key in stale:
        _attempts.pop(key, None)


def is_rate_limited(key: str, *, limit: int, window_seconds: int) -> bool:
    """Return True when `key` has exceeded `limit` events in the window."""
    now = time.monotonic()
    with _lock:
        _prune_stale(now, window_seconds)
        bucket = _attempts[key]
        cutoff = now - window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            return True
        bucket.append(now)
        return False


def reset_rate_limit(key: str) -> None:
    """Clear a bucket (e.g. after a successful login)."""
    with _lock:
        _attempts.pop(key, None)
