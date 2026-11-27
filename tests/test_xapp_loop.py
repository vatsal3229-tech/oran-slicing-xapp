"""Whole xApp (loop + aggregation + controller + log) with the fake E2 adapter."""

from __future__ import annotations

import json

from tests.helpers import report, xcfg
from xapp.adapters.fake import FakeE2Adapter
from xapp.loop import XappLoop
from xapp.model import KpmReport, UeMeas


def make(reports, mode="closed_loop", fail_sends=0, out=None):
    ad = FakeE2Adapter(reports, fail_sends=fail_sends)
    loop = XappLoop(xcfg(mode), ad, out_dir=out, log=lambda _s: None)
    loop.start()
    ad.run()
    return loop, ad


def test_initial_policy_sent_once_then_controller():
    reps = [report(t, 0.3, 26, 0.7, 26) for t in range(1, 10)]
    loop, ad = make(reps)
    assert ad.sent[0][1][0].min_ratio == 0  # initial push at first report
    actions = [r for r in loop.decisions.records if r["action"] != "init"]
    assert actions and actions[0]["action"] == "raise"
    assert loop.state.min_ratio == actions[-1]["new_min_ratio"]


def test_fixed_mode_sends_split_once_and_never_controls():
    reps = [report(t, 0.1, 10, 0.9, 42) for t in range(1, 30)]
    loop, ad = make(reps, mode="fixed")
    assert len(ad.sent) == 1
    pri = ad.sent[0][1][0]
    assert pri.slice == "priority" and pri.min_ratio == 30
    assert [r["action"] for r in loop.decisions.records] == ["init"]


def test_send_failure_is_logged_and_state_kept():
    reps = [report(t, 0.3, 26, 0.7, 26) for t in range(1, 6)]
    loop, _ = make(reps, fail_sends=2)  # init fails, first raise fails
    recs = loop.decisions.records
    assert recs[0]["sent_ok"] is False and "fake RMR" in recs[0]["error"]
    failed_raise = [r for r in recs if r["action"] == "raise" and not r["sent_ok"]]
    assert failed_raise
    assert loop.state.min_ratio == 0  # nothing was applied


def test_unmapped_ue_is_ignored():
    logs = []
    ad = FakeE2Adapter([KpmReport(1, (UeMeas(0, 500, 20), UeMeas(7, 900, 30)))])
    loop = XappLoop(xcfg(), ad, log=logs.append)
    loop.start()
    ad.run()
    assert loop.history[-1].slices["priority"].dl_mbps == 0.5
    assert loop.history[-1].slices["best_effort"].n_ues == 0
    assert any("not in ue_slice map" in s and "7" in s for s in logs)


def test_measures_report_period_and_writes_jsonl(tmp_path):
    reps = [report(1.0 + 1.02 * i, 0.3, 26, 0.7, 26) for i in range(6)]
    loop, _ = make(reps, out=tmp_path)
    assert all(abs(p - 1.02) < 1e-9 for p in loop.periods)
    ticks = [json.loads(x) for x in (tmp_path / "kpm_ticks.jsonl").read_text().splitlines()]
    assert len(ticks) == 6 and {"priority_mbps", "best_effort_mbps", "min_ratio"} <= set(ticks[0])
    decs = [json.loads(x) for x in (tmp_path / "decisions.jsonl").read_text().splitlines()]
    assert decs[0]["action"] == "init" and "trigger" in decs[0]
