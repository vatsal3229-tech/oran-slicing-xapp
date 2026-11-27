"""Plain data types shared by the adapter, controller, simulator and reports."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class UeMeas:
    """One UE's KPM measurements for one reporting period.

    Units are the gNB's (srsRAN_Project release_25_10, e2sm_kpm_du_meas_provider_impl.cpp):
      DRB.UEThpDl   -> kbit/s (real)
      RRU.PrbUsedDl -> mean PRBs per DL slot (integer)
    """

    ue_id: int  # gNB-CU-UE-F1AP-ID, as reported in KPM indication format 3
    dl_thp_kbps: float
    dl_prb_used: float


@dataclass(frozen=True)
class KpmReport:
    t: float  # seconds (xApp receive time, or simulator time)
    ues: tuple[UeMeas, ...]


@dataclass(frozen=True)
class SliceSample:
    """Per-slice view of one KPM report (sum over the slice's UEs)."""

    name: str
    dl_mbps: float
    prb_used: float  # mean PRBs per DL slot
    prb_used_ratio: float  # prb_used / cell PRBs, 0..1
    n_ues: int


@dataclass(frozen=True)
class Tick:
    t: float
    slices: dict[str, SliceSample]


@dataclass(frozen=True)
class SlicePolicy:
    """Slice PRB quota, as percentages of the cell's PRBs (O-RAN RRM policy ratios)."""

    slice: str
    min_ratio: int
    max_ratio: int
    dedicated_ratio: int = 0

    def __post_init__(self) -> None:
        if not (0 <= self.min_ratio <= self.max_ratio <= 100):
            raise ValueError(f"invalid ratios {self}")
        if not (0 <= self.dedicated_ratio <= 100):
            raise ValueError(f"invalid dedicated ratio {self}")


@dataclass(frozen=True)
class Decision:
    t: float
    action: str  # "raise" | "release" | "reset"
    reason: str
    old_min_ratio: int
    new_min_ratio: int
    policies: tuple[SlicePolicy, ...]
    trigger: dict[str, float] = field(default_factory=dict)  # metrics behind the decision
