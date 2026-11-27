"""Run one scenario in the simulator with the real xApp loop (fixed or closed loop).

  python -m sim.run --scenario experiments/scenarios/priority_step.yaml --mode closed_loop \
                    --seed 1 --out results/sim/priority_step/closed_loop/seed1
"""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from experiments import scenario as scn
from sim.cell import Cell, CellParams
from xapp import config as xcfg
from xapp.adapters.fake import FakeE2Adapter
from xapp.loop import XappLoop
from xapp.model import KpmReport


def simulate(sc: scn.Scenario, cfg: xcfg.XappConfig, seed: int, out: Path | None,
             cell_params: CellParams | None = None, quiet: bool = True) -> XappLoop:
    cell = Cell(cell_params or CellParams(), seed=seed)
    n = int(sc.duration_s / cell.p.period_s)

    def source() -> KpmReport | None:
        if cell._period >= n:
            return None
        t = cell.t
        return cell.step({s: sc.offered(s, t) for s in scn.SLICES},
                         {s: sc.channel_factor(s, t) for s in scn.SLICES})

    adapter = FakeE2Adapter(source, on_policy=lambda _t, pols: cell.apply_policy(list(pols)))
    loop = XappLoop(cfg, adapter, out_dir=out, log=(lambda _s: None) if quiet else print)
    loop.start()
    adapter.run()
    if out:
        meta = {"scenario": sc.name, "mode": cfg.mode, "seed": seed, "source": "simulator",
                "fixed_min_ratio": cfg.fixed_min_ratio,
                "target_mbps": cfg.priority_target_mbps,
                "cell_capacity_mbps": cfg.controller.cell_capacity_mbps,
                "cell": vars(cell.p)}
        (out / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return loop


def sim_config(base: xcfg.XappConfig, sc: scn.Scenario, mode: str) -> xcfg.XappConfig:
    """Simulator runs in normalised units: capacity 1.0, so targets are fractions."""
    ctl = replace(base.controller, cell_capacity_mbps=1.0)
    return replace(base, controller=ctl, mode=mode, fixed_min_ratio=sc.fixed_min_ratio)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--config", default="xapp/config/xapp.yaml")
    ap.add_argument("--mode", choices=["fixed", "closed_loop"], default="closed_loop")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", required=True)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    sc = scn.load(Path(a.scenario))
    cfg = sim_config(xcfg.load(Path(a.config)), sc, a.mode)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in ("decisions.jsonl", "kpm_ticks.jsonl"):
        (out / f).unlink(missing_ok=True)
    simulate(sc, cfg, a.seed, out, quiet=not a.verbose)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
