"""Plots + results table from run folders.

Layout expected (written by sim.run / experiments.run_testbed):
  <root>/<scenario>/<mode>/seed<N>/{kpm_ticks.jsonl, decisions.jsonl, meta.json}

  python -m experiments.report --root results/sim --scenarios experiments/scenarios

Metric definitions (one KPM report = one sample):
  effective target  e(t) = min(target, offered_priority(t)); samples with e(t) = 0 are
                    not scored (no priority traffic, nothing to miss)
  target miss rate  share of scored samples with priority thp < (1 - tol) * e(t)
  best-effort thp   mean best-effort throughput over the run
  control actions   decisions actually sent, excluding the initial policy push
  reaction time     per priority onset: seconds until priority thp >= (1 - tol) * e(t)
                    for 2 consecutive samples; mean over onsets ("n/r" if never reached
                    before that burst ended)
All throughputs are reported as fractions of the calibrated cell capacity.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from experiments import scenario as scn
from xapp.decision_log import read_jsonl

TOL = 0.10
MODES = ("fixed", "closed_loop")
MODE_LABEL = {"fixed": "fixed split", "closed_loop": "xApp (closed loop)"}
# Reference categorical palette (dataviz skill), slots 1-2; text/grid inks.
C_PRI, C_BE = "#257de0", "#f47230"
C_TEXT, C_MUTED, C_GRID = "#1f1f1f", "#6b6b6b", "#e4e4e4"


@dataclass
class RunMetrics:
    scenario: str
    mode: str
    seed: int
    miss_rate: float | None
    be_thp: float
    pri_thp: float
    actions: int
    reaction_s: float | None
    onsets: int
    reached: int


def _load_run(d: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
    return meta, read_jsonl(d / "kpm_ticks.jsonl"), read_jsonl(d / "decisions.jsonl")


def run_metrics(sc: scn.Scenario, meta: dict[str, Any], ticks: list[dict[str, Any]],
                decisions: list[dict[str, Any]]) -> RunMetrics:
    cap = float(meta["cell_capacity_mbps"])
    target = float(meta["target_mbps"]) / cap
    period = ticks[1]["t"] - ticks[0]["t"] if len(ticks) > 1 else 1.0
    t0 = ticks[0]["t"] - period if ticks else 0.0  # sample i covers (t_i - period, t_i]
    pri = [r["priority_mbps"] / cap for r in ticks]
    be = [r["best_effort_mbps"] / cap for r in ticks]
    times = [r["t"] - t0 for r in ticks]  # scenario time at the end of each sample
    eff = [min(target, sc.offered("priority", t - period / 2)) for t in times]
    scored = [(p, e) for p, e in zip(pri, eff) if e > 0]
    miss = (sum(1 for p, e in scored if p < (1 - TOL) * e) / len(scored)) if scored else None
    actions = sum(1 for d in decisions if d.get("action") != "init" and d.get("sent_ok"))
    reacts, onsets = [], sc.on_intervals("priority")
    for a, b in onsets:
        idx = [i for i, t in enumerate(times) if a < t <= b + period]
        hit = None
        for j in range(len(idx) - 1):
            i, k = idx[j], idx[j + 1]
            if pri[i] >= (1 - TOL) * eff[i] > 0 and pri[k] >= (1 - TOL) * max(eff[k], 1e-9):
                hit = times[i] - a
                break
        if hit is not None:
            reacts.append(hit)
    return RunMetrics(
        scenario=sc.name, mode=meta["mode"], seed=int(meta["seed"]), miss_rate=miss,
        be_thp=statistics.mean(be) if be else 0.0, pri_thp=statistics.mean(pri) if pri else 0.0,
        actions=actions, reaction_s=statistics.mean(reacts) if reacts else None,
        onsets=len(onsets), reached=len(reacts))


def _ms(xs: list[float]) -> str:
    xs = [x for x in xs if x is not None and not math.isnan(x)]
    if not xs:
        return "n/a"
    if len(xs) == 1:
        return f"{xs[0]:.2f}"
    return f"{statistics.mean(xs):.2f} ± {statistics.stdev(xs):.2f}"


def summarize(runs: list[RunMetrics], source: str) -> str:
    lines = [
        "| Scenario | Mode | Runs | Priority target miss rate | Best-effort thp (× cap) "
        "| Priority thp (× cap) | Control actions | Reaction time (s) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name in sorted({r.scenario for r in runs}):
        for mode in MODES:
            rs = [r for r in runs if r.scenario == name and r.mode == mode]
            if not rs:
                continue
            miss = [r.miss_rate for r in rs if r.miss_rate is not None]
            if miss:
                spread = f" ± {statistics.stdev(miss):.1%}" if len(miss) > 1 else ""
                miss_s = f"{statistics.mean(miss):.1%}{spread}"
            else:
                miss_s = "n/a (no priority traffic)"
            reach = sum(r.reached for r in rs)
            ons = sum(r.onsets for r in rs)
            react = _ms([r.reaction_s for r in rs if r.reaction_s is not None])
            react_s = f"{react} ({reach}/{ons} onsets reached)" if ons else "n/a"
            lines.append(
                f"| {name} | {MODE_LABEL[mode]} | {len(rs)} | {miss_s} | {_ms([r.be_thp for r in rs])} "
                f"| {_ms([r.pri_thp for r in rs])} | {_ms([float(r.actions) for r in rs])} | {react_s} |")
    note = (f"\nSource: **{source}**. Tolerance {TOL:.0%}. Mean ± sample std-dev over runs. "
            "Throughput as a fraction of calibrated cell capacity.\n")
    return "\n".join(lines) + "\n" + note


def plot_scenario(sc: scn.Scenario, runs: dict[str, Path], out: Path, source: str) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    modes = [m for m in MODES if m in runs]
    fig, axes = plt.subplots(len(modes), 1, figsize=(9, 2.7 * len(modes) + 0.6), sharex=True,
                             sharey=True, squeeze=False)
    for ax, mode in zip(axes[:, 0], modes):
        meta, ticks, decisions = _load_run(runs[mode])
        cap = float(meta["cell_capacity_mbps"])
        target = float(meta["target_mbps"]) / cap
        period = ticks[1]["t"] - ticks[0]["t"] if len(ticks) > 1 else 1.0
        t0 = ticks[0]["t"] - period
        t = [r["t"] - t0 for r in ticks]
        ax.plot(t, [r["priority_mbps"] / cap for r in ticks], color=C_PRI, lw=2, label="priority slice")
        ax.plot(t, [r["best_effort_mbps"] / cap for r in ticks], color=C_BE, lw=2,
                label="best-effort slice")
        eff = [min(target, sc.offered("priority", x - period / 2)) for x in t]
        ax.step(t, eff, where="pre", color=C_TEXT, lw=1, ls="--", label="priority target (effective)")
        acts = [d for d in decisions if d.get("action") != "init" and d.get("sent_ok")]
        for i, d in enumerate(acts):
            ax.axvline(d["t"] - t0, color=C_MUTED, lw=0.8, alpha=0.6,
                       label="control action" if i == 0 else None)
        for a, b in sc.on_intervals("priority"):
            ax.axvspan(a, b, color=C_PRI, alpha=0.06, lw=0)
        ax.set_title(f"{MODE_LABEL[mode]}" + (f" (fixed min ratio {meta['fixed_min_ratio']}%)"
                                              if mode == "fixed" else f", {len(acts)} actions"),
                     loc="left", fontsize=10, color=C_TEXT)
        ax.set_ylabel("DL thp (× capacity)", color=C_MUTED, fontsize=9)
        ax.grid(axis="y", color=C_GRID, lw=0.8)
        ax.set_ylim(0, 1.15)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
        ax.tick_params(colors=C_MUTED, labelsize=8)
    axes[-1, 0].set_xlabel("time (s); shaded = priority traffic on", color=C_MUTED, fontsize=9)
    h, lab = axes[0, 0].get_legend_handles_labels()
    for ax in axes[1:, 0]:
        h2, l2 = ax.get_legend_handles_labels()
        for hh, ll in zip(h2, l2):
            if ll not in lab:
                h.append(hh)
                lab.append(ll)
    seed = json.loads((runs[modes[0]] / "meta.json").read_text(encoding="utf-8"))["seed"]
    fig.suptitle(f"{sc.name} ({source}, seed {seed})", x=0.01, y=0.995, ha="left",
                 fontsize=11, color=C_TEXT)
    fig.legend(h, lab, loc="upper left", bbox_to_anchor=(0.01, 0.955), ncol=4, fontsize=8,
               frameon=False)
    fig.tight_layout(rect=(0, 0, 1, 0.9))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=130)
    plt.close(fig)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="results table + plots")
    ap.add_argument("--root", required=True, help="e.g. results/sim or results/testbed")
    ap.add_argument("--scenarios", default="experiments/scenarios")
    ap.add_argument("--plot-seed", type=int, default=1)
    a = ap.parse_args(argv)
    root = Path(a.root)
    scenarios = {s.name: s for s in scn.load_all(Path(a.scenarios))}
    runs: list[RunMetrics] = []
    source = "unknown"
    for name, sc in scenarios.items():
        plot_runs: dict[str, Path] = {}
        for mode in MODES:
            for d in sorted((root / name / mode).glob("seed*")):
                if not (d / "meta.json").exists():
                    continue
                meta, ticks, decisions = _load_run(d)
                source = meta.get("source", source)
                if ticks:
                    runs.append(run_metrics(sc, meta, ticks, decisions))
                if int(meta["seed"]) == a.plot_seed:
                    plot_runs[mode] = d
        if plot_runs:
            plot_scenario(sc, plot_runs, root / "plots" / f"{name}.png", source)
    if not runs:
        print(f"no runs under {root}")
        return 1
    table = summarize(runs, source)
    (root / "summary.md").write_text(table, encoding="utf-8")
    with open(root / "runs.csv", "w", encoding="utf-8") as f:
        f.write("scenario,mode,seed,miss_rate,be_thp,pri_thp,actions,reaction_s,onsets,reached\n")
        for r in runs:
            f.write(f"{r.scenario},{r.mode},{r.seed},{r.miss_rate},{r.be_thp:.4f},{r.pri_thp:.4f},"
                    f"{r.actions},{r.reaction_s},{r.onsets},{r.reached}\n")
    print(table)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
