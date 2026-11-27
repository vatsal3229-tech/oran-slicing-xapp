"""xApp configuration (xapp/config/xapp.yaml). All controller thresholds live here."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class SliceDef:
    name: str
    sst: int
    sd: int
    target_fraction: float | None = None  # of calibrated cell capacity; None = best effort


@dataclass(frozen=True)
class ControllerParams:
    """Thresholds for xapp.controller.decide(). See docs/DESIGN.md, 'Controller'."""

    cell_capacity_mbps: float  # measured by experiments/calibrate.py; never assumed
    cell_prbs: int = 52  # 10 MHz, 15 kHz SCS (gNB config); RRU.PrbAvailDl reports it too
    window: int = 3  # samples averaged (KPM period ~1 s -> ~3 s)
    active_mbps: float = 0.2  # priority slice counts as "has demand" above this
    miss_margin: float = 0.10  # miss if thp < target * (1 - miss_margin)
    meet_margin: float = 0.15  # comfortably met if thp > target * (1 + meet_margin)
    starved_margin: float = 0.05  # "using its whole reservation": used >= min - margin
    unused_margin: float = 0.15  # reservation unused if used < min - margin
    step_up: int = 20  # max percentage points per raise
    raise_gain: float = 2.0  # min-ratio points per point of missing share (see controller doc)
    aim_margin: float = 0.05  # raises aim at target * (1 + aim_margin), inside the dead band
    step_down: int = 5  # max percentage points per release (slower than raise)
    min_floor: int = 0
    min_ceiling: int = 80  # never reserve more than this for the priority slice
    cooldown_s: float = 5.0  # >= window + actuation delay, so decisions see post-action data
    idle_samples: int = 5  # consecutive no-demand samples before resetting to the floor
    # Release a reservation the priority slice is not using (idle reset + "unused" release).
    # Default False: srsRAN's min ratio is not dedicated, so an unused reservation costs the
    # best-effort slice nothing, while giving it up costs a re-raise at the next burst.
    # Set True if the gNB enforces dedicated PRBs (ded_prb_policy_ratio > 0).
    release_unused: bool = False

    def __post_init__(self) -> None:
        if self.cell_capacity_mbps <= 0:
            raise ValueError("cell_capacity_mbps must come from calibration and be > 0")
        if not (0 <= self.min_floor <= self.min_ceiling <= 100):
            raise ValueError("need 0 <= min_floor <= min_ceiling <= 100")
        if self.step_up <= 0 or self.step_down <= 0 or self.window <= 0:
            raise ValueError("steps and window must be positive")


@dataclass(frozen=True)
class E2Params:
    e2_node_id: str = "gnbd_001_001_00019b_0"
    kpm_ran_func_id: int = 2
    rc_ran_func_id: int = 3
    ccc_ran_func_id: int = 4
    report_period_ms: int = 1000
    granul_period_ms: int = 1000
    actuator: str = "ccc"  # "ccc" (cell-level slice policy) or "rc" (RC style 2 action 6)
    plmn: str = "00101"
    nr_cell_id_hex: str = "00066C000"  # gnb_id 411 (22 bits) << 14 | cell 0, as in e2sm_ccc_module
    rc_ue_id: int = 0  # gNB-CU-UE-F1AP-ID used in the RC control header


@dataclass(frozen=True)
class XappConfig:
    priority: SliceDef
    best_effort: SliceDef
    ue_slice: dict[int, str]  # gNB-CU-UE-F1AP-ID -> slice name
    controller: ControllerParams
    e2: E2Params = field(default_factory=E2Params)
    mode: str = "closed_loop"  # "closed_loop" | "fixed"
    fixed_min_ratio: int = 0  # used when mode == "fixed" (baseline)

    @property
    def priority_target_mbps(self) -> float:
        assert self.priority.target_fraction is not None
        return self.priority.target_fraction * self.controller.cell_capacity_mbps


def from_dict(d: dict[str, Any]) -> XappConfig:
    s = d["slices"]
    pri = SliceDef("priority", int(s["priority"]["sst"]), int(s["priority"]["sd"]),
                   float(s["priority"]["target_fraction"]))
    be = SliceDef("best_effort", int(s["best_effort"]["sst"]), int(s["best_effort"]["sd"]))
    ue_slice = {int(k): str(v) for k, v in d["ue_slice"].items()}
    for v in ue_slice.values():
        if v not in ("priority", "best_effort"):
            raise ValueError(f"unknown slice {v!r} in ue_slice")
    mode = d.get("mode", "closed_loop")
    if mode not in ("closed_loop", "fixed"):
        raise ValueError("mode must be closed_loop or fixed")
    e2 = E2Params(**d.get("e2", {}))
    if e2.actuator not in ("ccc", "rc"):
        raise ValueError("e2.actuator must be ccc or rc")
    return XappConfig(
        priority=pri,
        best_effort=be,
        ue_slice=ue_slice,
        controller=ControllerParams(**d["controller"]),
        e2=e2,
        mode=mode,
        fixed_min_ratio=int(d.get("fixed_min_ratio", 0)),
    )


def load(path: Path) -> XappConfig:
    return from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
