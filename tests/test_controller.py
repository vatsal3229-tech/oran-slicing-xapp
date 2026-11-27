"""Controller unit tests on synthetic traces (no testbed, no E2)."""

from __future__ import annotations

from itertools import pairwise

import pytest

from tests.helpers import params, tick
from xapp.controller import ControllerState, decide, policies_for

TARGET = 0.6


def run(trace, p=None, state=None, target=TARGET):
    """Feed ticks one by one like the loop does; return (decisions, final state)."""
    p = p or params()
    state = state or ControllerState()
    hist, decisions = [], []
    for tk in trace:
        hist.append(tk)
        d, state = decide(hist, state, p, target)
        if d:
            decisions.append(d)
    return decisions, state


def test_empty_history_does_nothing():
    d, s = decide([], ControllerState(), params(), TARGET)
    assert d is None and s == ControllerState()


def test_no_demand_never_acts():
    trace = [tick(t, 0.0, 0.0, be_mbps=1.0, be_used=1.0) for t in range(1, 60)]
    decisions, state = run(trace)
    assert decisions == []
    assert state.min_ratio == 0


def test_waits_for_full_window_before_acting():
    trace = [tick(1, 0.4, 0.5), tick(2, 0.4, 0.5)]
    decisions, _ = run(trace, params(window=3))
    assert decisions == []


def test_starved_below_target_raises_sized_from_gap():
    # 0.4 of target 0.6 while using 50% of PRBs: aim 0.63 -> extra share 0.5*(0.63/0.4-1)=0.2875
    trace = [tick(t, 0.4, 0.5) for t in range(1, 4)]
    decisions, state = run(trace, params(step_up=100))
    assert len(decisions) == 1
    d = decisions[0]
    assert d.action == "raise" and d.old_min_ratio == 0
    assert d.new_min_ratio == 58  # ceil(2.0 * 0.2875 * 100)
    assert state.min_ratio == 58
    assert d.trigger["pri_mbps"] == pytest.approx(0.4)


def test_raise_is_capped_by_step_up_and_ceiling():
    trace = [tick(t, 0.1, 0.5) for t in range(1, 4)]
    decisions, _ = run(trace, params(step_up=20))
    assert decisions[0].new_min_ratio == 20
    _, s = run(trace, params(step_up=100, min_ceiling=40))
    assert s.min_ratio == 40


def test_demand_limited_slice_gets_no_more_prbs():
    # Below target but only using 20% while 50% is reserved: more PRBs would not help.
    trace = [tick(t, 0.3, 0.2) for t in range(1, 10)]
    decisions, state = run(trace, state=ControllerState(min_ratio=50))
    assert [d for d in decisions if d.action == "raise"] == []
    assert state.min_ratio == 50  # release_unused is off by default: keep the reservation


def test_release_unused_when_enabled():
    trace = [tick(t, 0.3, 0.2) for t in range(1, 10)]
    decisions, state = run(trace, params(release_unused=True), ControllerState(min_ratio=50))
    assert decisions and decisions[0].action == "release"
    assert state.min_ratio < 50


def test_idle_reset_only_when_release_unused():
    idle = [tick(t, 0.0, 0.0, 1.0, 1.0) for t in range(1, 20)]
    decisions, state = run(idle, state=ControllerState(min_ratio=40))
    assert decisions == [] and state.min_ratio == 40
    decisions, state = run(idle, params(release_unused=True, idle_samples=5),
                           ControllerState(min_ratio=40))
    # the "unused" release fires first (window full at t=3), then the idle reset
    assert [d.action for d in decisions] == ["release", "reset"]
    assert state.min_ratio == 0


def test_release_when_comfortably_above_target():
    # 0.8 >> 0.6*1.15 with 60% used: losing 5 points (~0.067) still leaves > 0.63
    trace = [tick(t, 0.8, 0.6) for t in range(1, 4)]
    decisions, state = run(trace, state=ControllerState(min_ratio=50))
    assert decisions[0].action == "release"
    assert decisions[0].new_min_ratio == 45
    assert state.min_ratio == 45


def test_no_release_if_it_would_drop_below_aim():
    # 0.70 > 0.69 meets the "comfortable" bar, but 0.70 - 5*0.70/60 = 0.642 > 0.63 ... use 0.695/66%
    trace = [tick(t, 0.695, 0.66) for t in range(1, 4)]
    p = params(step_down=10)  # 0.695 - 10*0.695/66 = 0.590 < 0.63 -> blocked
    decisions, _ = run(trace, p, ControllerState(min_ratio=40))
    assert decisions == []


def test_dead_band_holds_steady():
    # between 0.54 (miss) and 0.69 (comfortable): no action at all
    trace = [tick(t, 0.6 + (0.04 if t % 2 else -0.04), 0.6) for t in range(1, 120)]
    decisions, _ = run(trace, state=ControllerState(min_ratio=30))
    assert decisions == []


def test_cooldown_spaces_actions():
    trace = [tick(t, 0.2, 0.5) for t in range(1, 30)]
    decisions, _ = run(trace, params(cooldown_s=5.0, step_up=5, min_ceiling=80))
    gaps = [b.t - a.t for a, b in pairwise(decisions)]
    assert decisions and all(g >= 5.0 for g in gaps)


def test_requires_current_demand_to_raise():
    # traffic just stopped: the window mean still shows demand, the latest sample does not
    trace = [tick(1, 0.4, 0.5), tick(2, 0.4, 0.5), tick(3, 0.0, 0.0)]
    decisions, _ = run(trace)
    assert decisions == []


def test_oscillation_bounded_on_noisy_trace_around_threshold():
    """Plant: share = (1 + min)/2 * 1.0 (srsRAN-like: min on top of a fair share), noisy.
    The controller must settle: few actions, no up/down flapping."""
    import random

    rng = random.Random(7)
    p = params()
    state = ControllerState()
    hist, decisions = [], []
    for t in range(1, 301):
        share = (1 + state.min_ratio / 100) / 2
        thp = share * (1 + rng.gauss(0, 0.05))
        hist.append(tick(t, thp, share))
        d, state = decide(hist, state, p, TARGET)
        if d:
            decisions.append(d)
    assert len(decisions) <= 8, [(d.t, d.action, d.new_min_ratio) for d in decisions]
    flips = sum(1 for a, b in pairwise(decisions) if a.action != b.action and b.t - a.t < 15)
    assert flips <= 2
    # and it ends up meeting the target on average over the last minute
    tail = [h.slices["priority"].dl_mbps for h in hist[-60:]]
    assert sum(tail) / len(tail) >= TARGET * 0.95


def test_policies_for_keeps_best_effort_open():
    pri, be = policies_for(35)
    assert (pri.slice, pri.min_ratio, pri.max_ratio) == ("priority", 35, 100)
    assert (be.slice, be.min_ratio, be.max_ratio) == ("best_effort", 0, 100)


def test_params_validation():
    with pytest.raises(ValueError):
        params(cell_capacity_mbps=0)
    with pytest.raises(ValueError):
        params(min_floor=50, min_ceiling=40)
