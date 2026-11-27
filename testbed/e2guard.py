"""E2 reconnect guard (known quirk from the oran-sc-ric README).

"The RIC uses 60s time-to-wait. Therefore, after disconnecting from RIC, an E2
agent (inside gNB) has to wait 60s before trying to connect again. Otherwise,
the RIC sends an E2 SETUP FAILURE message and gNB is not connected to the RIC."

So before starting the gNB we compute how long is left in that window. If the
RIC itself was (re)created after the gNB disconnected, the RIC has no memory of
the old association and there is nothing to wait for.
"""

from __future__ import annotations


def remaining_wait(now: float, e2_disconnected_at: float | None, ric_started_at: float | None,
                   window_s: float = 60.0) -> float:
    """Seconds to wait before the E2 agent may reconnect (0 if none)."""
    if e2_disconnected_at is None:
        return 0.0
    if ric_started_at is not None and ric_started_at > e2_disconnected_at:
        return 0.0
    left = window_s - (now - e2_disconnected_at)
    return max(0.0, left)
