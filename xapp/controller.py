"""Slice PRB controller: a pure function from recent metrics to a decision.

No E2, no I/O, no clock: everything it needs is in its arguments, so it can be
tested with synthetic traces and replayed offline.

What it controls: the priority slice's *minimum* PRB ratio. The best-effort
slice keeps min 0 / max 100 and gets whatever is left.

How srsRAN uses a min ratio (release_25_10, lib/scheduler/slicing/
inter_slice_scheduler.cpp): while a slice has fewer RBs than its minRB in a
slot, it gets an extra high-priority candidate up to minRB; the remaining RBs
are shared by slice priority, delay and round robin. So the min ratio is a
priority guarantee *on top of* a share of the rest, not a dedicated partition,
and unused reserved RBs are not wasted. With both slices backlogged, raising
min by D percentage points moves the slice's share by only ~D/2. That is why
the raise step below is the measured gap times `raise_gain` (default 2).

Decisions use the mean of the last `window` samples ("thp", "used").

  raise    priority has demand (mean AND latest thp > active_mbps)
           AND misses its target (thp < target * (1 - miss_margin))
           AND is using its whole reservation (used >= min - starved_margin)
           -> min += clamp(raise_gain * extra_share, 1, step_up)
              where extra_share = used * (target * (1 + aim_margin) / thp - 1),
              computed over the window's active samples only
           The "using its reservation" condition separates "starved by the other
           slice" from "not offering more traffic": if the slice does not even
           use the PRBs it has, more PRBs will not help.

  release  priority comfortably meets target (thp > target * (1 + meet_margin))
           AND would still meet it after losing step_down PRB points,
           assuming its current per-PRB rate
           -> min -= step_down
           This is the only case where the reservation takes PRBs away from best
           effort, so it is the only case where releasing gains anything.

  only if release_unused (off by default):
  release  it leaves its reservation unused (used < min - unused_margin)
  reset    no demand for idle_samples consecutive samples -> min = min_floor
           Off by default because the min ratio is not dedicated (see above): an
           idle reservation costs nothing, and dropping it means re-raising it,
           with a reaction delay, at the next burst.

Anti-oscillation: hysteresis (dead band between miss and meet thresholds, plus
the predictive release check), step limits (release slower than raise), and a
cooldown so each action's effect shows up in KPM (period ~1 s) before the next.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, replace

from xapp.config import ControllerParams
from xapp.model import Decision, SlicePolicy, Tick


@dataclass(frozen=True)
class ControllerState:
    min_ratio: int = 0
    last_action_t: float | None = None
    idle_count: int = 0


def policies_for(min_ratio: int, dedicated: int = 0) -> tuple[SlicePolicy, ...]:
    return (
        SlicePolicy("priority", min_ratio=min_ratio, max_ratio=100,
                    dedicated_ratio=min(dedicated, min_ratio)),
        SlicePolicy("best_effort", min_ratio=0, max_ratio=100, dedicated_ratio=0),
    )


def _mean(xs: Sequence[float]) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def decide(history: Sequence[Tick], state: ControllerState, p: ControllerParams,
           target_mbps: float) -> tuple[Decision | None, ControllerState]:
    """Return (decision or None, new state). `history` is oldest-first."""
    if not history:
        return None, state
    now = history[-1].t
    recent = history[-p.window:]
    pri = [t.slices["priority"] for t in recent]
    thp = _mean([s.dl_mbps for s in pri])
    used = _mean([s.prb_used_ratio for s in pri])
    thp_now = pri[-1].dl_mbps
    cur = state.min_ratio
    trigger = {"pri_mbps": round(thp, 4), "pri_prb_used_ratio": round(used, 4),
               "pri_mbps_now": round(thp_now, 4), "target_mbps": round(target_mbps, 4),
               "min_ratio": float(cur)}
    if "best_effort" in recent[-1].slices:
        trigger["be_mbps"] = round(_mean([t.slices["best_effort"].dl_mbps for t in recent]), 4)

    # idle tracking runs every sample (also during cooldown)
    idle = state.idle_count + 1 if thp_now <= p.active_mbps else 0
    state = replace(state, idle_count=idle)

    if state.last_action_t is not None and now - state.last_action_t < p.cooldown_s:
        return None, state
    if len(recent) < p.window:
        return None, state  # not enough data for a stable mean yet

    def act(action: str, new: int, reason: str) -> tuple[Decision | None, ControllerState]:
        new = max(p.min_floor, min(p.min_ceiling, new))
        if new == cur:
            return None, state
        d = Decision(t=now, action=action, reason=reason, old_min_ratio=cur, new_min_ratio=new,
                     policies=policies_for(new), trigger=trigger)
        return d, replace(state, min_ratio=new, last_action_t=now)

    cur_frac = cur / 100.0

    if p.release_unused and idle >= p.idle_samples and cur > p.min_floor:
        return act("reset", p.min_floor, f"no demand for {idle} samples")

    has_demand = thp > p.active_mbps and thp_now > p.active_mbps
    if has_demand and thp < target_mbps * (1 - p.miss_margin) and used >= cur_frac - p.starved_margin:
        # size from the active samples only: at a traffic onset that is just the latest
        # sample; in steady state it is the window mean (robust to one noisy report)
        act_s = [s for s in pri if s.dl_mbps > p.active_mbps]
        thp_a = _mean([s.dl_mbps for s in act_s])
        used_a = _mean([s.prb_used_ratio for s in act_s])
        aim = target_mbps * (1 + p.aim_margin)
        extra = used_a * (aim / thp_a - 1.0) if thp_a > 0 and used_a > 0 else p.step_up / 100.0
        step = max(1, min(p.step_up, math.ceil(p.raise_gain * extra * 100)))
        return act("raise", cur + step,
                   f"below target ({thp:.3f} < {target_mbps:.3f}) and using its reservation")

    if cur > p.min_floor:
        if p.release_unused and used < cur_frac - p.unused_margin:
            return act("release", cur - p.step_down,
                       f"reservation unused (uses {used:.0%} of PRBs, reserved {cur}%)")
        if thp > target_mbps * (1 + p.meet_margin) and used > 0:
            per_point = thp / (used * 100)  # throughput per PRB percentage point
            after = thp - p.step_down * per_point
            if after >= target_mbps * (1 + p.aim_margin):
                return act("release", cur - p.step_down,
                           f"above target ({thp:.3f} > {target_mbps:.3f}, "
                           f"~{after:.3f} after release)")
    return None, state
