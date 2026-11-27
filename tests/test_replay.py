"""Controller replay tests: the real xApp loop against the slice-level simulator,
on every scenario file. These are the CI guard rails for controller changes."""

from __future__ import annotations

from pathlib import Path

import pytest

from experiments import report
from experiments import scenario as scn
from sim.cell import water_fill
from sim.run import sim_config, simulate
from xapp import config as xcfg

ROOT = Path(__file__).resolve().parents[1]
BASE = xcfg.load(ROOT / "xapp/config/xapp.yaml")
SCENARIOS = {s.name: s for s in scn.load_all(ROOT / "experiments/scenarios")}


def metrics(name: str, mode: str, seed: int, tmp_path: Path) -> report.RunMetrics:
    sc = SCENARIOS[name]
    out = tmp_path / f"{name}-{mode}-{seed}"
    out.mkdir()
    simulate(sc, sim_config(BASE, sc, mode), seed, out)
    meta, ticks, decisions = report._load_run(out)
    return report.run_metrics(sc, meta, ticks, decisions)


def test_water_fill_min_is_a_guarantee_not_a_partition():
    # priority idle: its 30-PRB guarantee is not wasted, best effort gets everything
    a = water_fill({"p": 0.0, "b": 100.0}, {"p": 30.0, "b": 0.0}, {"p": 52.0, "b": 52.0}, 52.0)
    assert a == {"p": 0.0, "b": 52.0}
    # both backlogged: guarantee first, the rest shared equally
    a = water_fill({"p": 100.0, "b": 100.0}, {"p": 20.0, "b": 0.0}, {"p": 52.0, "b": 52.0}, 52.0)
    assert a["p"] == pytest.approx(36.0) and a["b"] == pytest.approx(16.0)
    # max caps
    a = water_fill({"p": 100.0, "b": 100.0}, {"p": 0.0, "b": 0.0}, {"p": 10.0, "b": 52.0}, 52.0)
    assert a == {"p": 10.0, "b": 42.0}


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_xapp_tracks_channel_degradation_where_fixed_split_cannot(seed, tmp_path):
    fixed = metrics("priority_channel_drop", "fixed", seed, tmp_path)
    xapp = metrics("priority_channel_drop", "closed_loop", seed, tmp_path)
    assert xapp.miss_rate is not None and fixed.miss_rate is not None
    assert xapp.miss_rate < 0.25 < fixed.miss_rate


@pytest.mark.parametrize("name", ["both_full_load", "bursty_priority", "priority_step"])
def test_closed_loop_is_stable(name, tmp_path):
    m = metrics(name, "closed_loop", 1, tmp_path)
    duration = SCENARIOS[name].duration_s
    assert m.actions <= duration / 15, f"{m.actions} actions in {duration}s: oscillating?"
    assert m.miss_rate is not None and m.miss_rate < 0.15
    assert m.reached == m.onsets


def test_no_priority_traffic_means_no_actions_and_full_best_effort(tmp_path):
    m = metrics("best_effort_only", "closed_loop", 1, tmp_path)
    assert m.actions == 0
    assert m.be_thp > 0.9


def test_reaction_time_within_a_few_kpm_periods(tmp_path):
    m = metrics("priority_step", "closed_loop", 1, tmp_path)
    assert m.reaction_s is not None and m.reaction_s <= 8.0
