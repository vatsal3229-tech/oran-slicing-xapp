"""Run every scenario x {fixed, closed_loop} x seeds in the simulator, then the report.

  python -m experiments.run_sim --seeds 1 2 3 4 5 --out results/sim
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from experiments import report
from experiments import scenario as scn
from sim.run import sim_config, simulate
from xapp import config as xcfg


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--scenarios", default="experiments/scenarios")
    ap.add_argument("--config", default="xapp/config/xapp.yaml")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    ap.add_argument("--out", default="results/sim")
    a = ap.parse_args(argv)
    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    base = xcfg.load(Path(a.config))
    for sc in scn.load_all(Path(a.scenarios)):
        for mode in report.MODES:
            cfg = sim_config(base, sc, mode)
            for seed in a.seeds:
                d = out / sc.name / mode / f"seed{seed}"
                d.mkdir(parents=True)
                simulate(sc, cfg, seed, d)
        print(f"simulated {sc.name}")
    return report.main(["--root", str(out), "--scenarios", a.scenarios])


if __name__ == "__main__":
    raise SystemExit(main())
