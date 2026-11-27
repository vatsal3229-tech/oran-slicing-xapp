"""Slice-level cell model (one report per KPM period, not per slot).

Per period:
  1. each slice's demand in PRBs = (offered load + backlog) / (capacity per PRB)
  2. inter-slice allocation, modelled on the *behaviour* of srsRAN's slice policy:
       a) every slice first gets min(its min-ratio PRBs, its demand)
          (the min ratio is a guarantee, not a dedication: unused PRBs are not wasted)
       b) the leftover PRBs are water-filled among slices that still have demand,
          each capped at its max-ratio PRBs
  3. served = allocated PRBs x per-PRB throughput (with channel noise); the rest
     is queued, up to `buffer_s` seconds of traffic (beyond that, dropped)
  4. a new policy takes effect `control_delay_periods` periods after it was sent

Units are fractions of cell capacity: capacity 1.0 means the whole cell's DL
throughput. Results are therefore reported normalised, never as Mb/s.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from xapp.model import KpmReport, SlicePolicy, UeMeas


@dataclass
class CellParams:
    n_prb: int = 52
    capacity: float = 1.0  # cell throughput at full load, normalised
    period_s: float = 1.0  # KPM report period
    noise: float = 0.05  # std-dev of per-period channel efficiency (relative)
    buffer_s: float = 1.0  # queue cap, seconds of offered traffic
    control_delay_periods: int = 1
    kpm_noise: float = 0.02  # relative measurement noise on reported throughput


@dataclass
class SliceState:
    name: str
    ue_id: int
    min_prb: int = 0
    max_prb: int = 52
    backlog: float = 0.0  # queued traffic (capacity-seconds)
    eff: float = 1.0  # channel efficiency multiplier (random walk around 1)
    ch: float = 1.0  # scenario channel factor (e.g. UE moves away)


def water_fill(demand: dict[str, float], floor: dict[str, float], cap: dict[str, float],
               total: float) -> dict[str, float]:
    """Give each slice min(floor, demand); share the rest up to min(cap, demand)."""
    alloc = {k: min(floor[k], demand[k], cap[k]) for k in demand}
    left = total - sum(alloc.values())
    active = {k for k in demand if alloc[k] < min(demand[k], cap[k]) - 1e-9}
    while left > 1e-9 and active:
        share = left / len(active)
        for k in sorted(active):
            room = min(demand[k], cap[k]) - alloc[k]
            give = min(room, share)
            alloc[k] += give
            left -= give
        active = {k for k in active if alloc[k] < min(demand[k], cap[k]) - 1e-9}
    return alloc


@dataclass
class Cell:
    p: CellParams
    seed: int = 0
    slices: dict[str, SliceState] = field(default_factory=dict)
    t: float = 0.0
    _pending: list[tuple[int, tuple[SlicePolicy, ...]]] = field(default_factory=list)
    _period: int = 0

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)
        if not self.slices:
            self.slices = {"priority": SliceState("priority", 0, max_prb=self.p.n_prb),
                           "best_effort": SliceState("best_effort", 1, max_prb=self.p.n_prb)}

    def apply_policy(self, policies: tuple[SlicePolicy, ...] | list[SlicePolicy]) -> None:
        self._pending.append((self._period + self.p.control_delay_periods, tuple(policies)))

    def _activate_policies(self) -> None:
        due = [p for when, p in self._pending if when <= self._period]
        self._pending = [(w, p) for w, p in self._pending if w > self._period]
        for pols in due:
            for pol in pols:
                s = self.slices[pol.slice]
                s.min_prb = int(pol.min_ratio / 100 * self.p.n_prb)
                s.max_prb = int(pol.max_ratio / 100 * self.p.n_prb)

    def step(self, offered: dict[str, float],
             channel: dict[str, float] | None = None) -> KpmReport:
        """Advance one period with `offered` load per slice; return its KPM report.

        `channel` scales a slice's per-PRB efficiency (1.0 = nominal)."""
        self._activate_policies()
        per_prb = self.p.capacity / self.p.n_prb
        demand, floor, cap = {}, {}, {}
        for name, s in self.slices.items():
            s.eff = max(0.5, min(1.5, s.eff + self.rng.gauss(0, self.p.noise) - 0.2 * (s.eff - 1)))
            s.ch = (channel or {}).get(name, 1.0)
            want = offered.get(name, 0.0) * self.p.period_s + s.backlog
            demand[name] = want / (per_prb * s.eff * s.ch * self.p.period_s)
            floor[name], cap[name] = float(s.min_prb), float(s.max_prb)
        alloc = water_fill(demand, floor, cap, float(self.p.n_prb))
        ues = []
        for name, s in self.slices.items():
            served = alloc[name] * per_prb * s.eff * s.ch * self.p.period_s
            want = offered.get(name, 0.0) * self.p.period_s + s.backlog
            s.backlog = min(max(0.0, want - served), offered.get(name, 0.0) * self.p.buffer_s)
            thp = served / self.p.period_s
            thp_meas = max(0.0, thp * (1 + self.rng.gauss(0, self.p.kpm_noise)))
            # report in the gNB's units: kbit/s with capacity 1.0 == 1 Mb/s, PRBs per slot
            ues.append(UeMeas(ue_id=s.ue_id, dl_thp_kbps=thp_meas * 1000.0,
                              dl_prb_used=round(alloc[name])))
        self._period += 1
        self.t += self.p.period_s
        return KpmReport(t=self.t, ues=tuple(ues))
