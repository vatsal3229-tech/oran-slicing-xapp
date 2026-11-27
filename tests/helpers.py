"""Shared test helpers: synthetic ticks/reports and controller params."""

from __future__ import annotations

from xapp.config import ControllerParams, E2Params, SliceDef, XappConfig
from xapp.model import KpmReport, SliceSample, Tick, UeMeas

PRBS = 52


def tick(t: float, pri_mbps: float, pri_used: float, be_mbps: float = 0.5, be_used: float = 0.5) -> Tick:
    """pri_used / be_used are PRB-used ratios (0..1)."""
    return Tick(t=t, slices={
        "priority": SliceSample("priority", pri_mbps, pri_used * PRBS, pri_used, 1),
        "best_effort": SliceSample("best_effort", be_mbps, be_used * PRBS, be_used, 1),
    })


def params(**kw: object) -> ControllerParams:
    base = {"cell_capacity_mbps": 1.0, "active_mbps": 0.05}  # as in xapp/config/xapp.yaml
    base.update(kw)
    return ControllerParams(**base)  # type: ignore[arg-type]


def xcfg(mode: str = "closed_loop", **ctl: object) -> XappConfig:
    return XappConfig(
        priority=SliceDef("priority", 1, 1, 0.6),
        best_effort=SliceDef("best_effort", 1, 2),
        ue_slice={0: "priority", 1: "best_effort"},
        controller=params(**ctl),
        e2=E2Params(),
        mode=mode,
        fixed_min_ratio=30,
    )


def report(t: float, pri_mbps: float, pri_prb: float, be_mbps: float, be_prb: float) -> KpmReport:
    return KpmReport(t=t, ues=(UeMeas(0, pri_mbps * 1000, pri_prb), UeMeas(1, be_mbps * 1000, be_prb)))
