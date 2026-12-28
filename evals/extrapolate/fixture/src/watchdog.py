"""Worker liveness monitor: alerts if no heartbeat arrives within deadline."""

import time


def check_worker_liveness(last_heartbeat_ts: float, timeout_sec: float = 120.0) -> bool:
    """Silence itself is the failure mode when a worker hangs."""
    return (time.time() - last_heartbeat_ts) <= timeout_sec
