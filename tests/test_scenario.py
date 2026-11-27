from __future__ import annotations

from pathlib import Path

import pytest

from experiments import scenario as scn
from experiments.run_testbed import flows_for
from experiments.traffic import client_cmd, received_mbps

ROOT = Path(__file__).resolve().parents[1]


def test_all_scenario_files_load():
    names = {s.name for s in scn.load_all(ROOT / "experiments/scenarios")}
    assert {"both_full_load", "bursty_priority", "best_effort_only", "priority_step"} <= names


def test_onoff_schedule():
    sc = scn.from_dict({"name": "x", "duration_s": 60, "traffic": {"priority": [
        {"kind": "onoff", "start": 10, "end": 50, "rate": 0.5, "on_s": 10, "off_s": 5}]}})
    assert sc.offered("priority", 9.9) == 0
    assert sc.offered("priority", 10) == 0.5
    assert sc.offered("priority", 20.5) == 0
    assert sc.on_intervals("priority") == [(10, 20), (25, 35), (40, 50)]
    assert sc.onsets("priority") == [10, 25, 40]


def test_bad_scenarios_rejected():
    with pytest.raises(ValueError):
        scn.from_dict({"name": "x", "duration_s": 1, "traffic": {"gold": []}})
    with pytest.raises(ValueError):
        scn.from_dict({"name": "x", "duration_s": 1, "traffic": {"priority": [
            {"kind": "burst", "start": 0, "end": 1, "rate": 1}]}})


def test_rates_scale_with_calibrated_capacity():
    sc = scn.load(ROOT / "experiments/scenarios/priority_step.yaml")
    flows = flows_for(sc, capacity_mbps=20.0)
    pri = [f for f in flows if f.ue_netns == "ue1"]
    assert pri[0].start == 40 and pri[0].duration == 60 and pri[0].mbps == pytest.approx(16.0)
    cmd = client_cmd(pri[0], "10.53.1.1")
    assert cmd[:5] == ["ip", "netns", "exec", "ue1", "iperf3"]
    assert "-R" in cmd and "-u" in cmd and "16.000M" in cmd


def test_iperf_json_parsing():
    assert received_mbps('{"end": {"sum": {"bits_per_second": 12500000}}}') == 12.5
    assert received_mbps("iperf3: error - unable to connect") is None
