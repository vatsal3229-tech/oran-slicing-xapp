"""xApp entry point (runs in the slicing_xapp container).

  XAPP_CONFIG=/opt/slicing/config/xapp.yaml XAPP_OUT_DIR=/opt/slicing/out python -m xapp.main
"""

from __future__ import annotations

import argparse
import os
import signal
import statistics
import sys
from pathlib import Path

from xapp import config as cfgmod
from xapp.loop import XappLoop


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="closed-loop slicing xApp")
    ap.add_argument("--config", default=os.environ.get("XAPP_CONFIG", "xapp/config/xapp.yaml"))
    ap.add_argument("--out", default=os.environ.get("XAPP_OUT_DIR", "runs/xapp_out"))
    ap.add_argument("--mode", choices=["closed_loop", "fixed"],
                    default=os.environ.get("XAPP_MODE") or None, help="override config mode")
    env_ratio = os.environ.get("XAPP_FIXED_MIN_RATIO")
    ap.add_argument("--fixed-min-ratio", type=int, default=int(env_ratio) if env_ratio else None,
                    help="override fixed_min_ratio")
    args = ap.parse_args(argv)

    cfg = cfgmod.load(Path(args.config))
    if args.mode or args.fixed_min_ratio is not None:
        from dataclasses import replace
        cfg = replace(cfg, mode=args.mode or cfg.mode,
                      fixed_min_ratio=(args.fixed_min_ratio if args.fixed_min_ratio is not None
                                       else cfg.fixed_min_ratio))

    from xapp.adapters.ric import RicE2Adapter  # needs the upstream lib + RMR (container)

    adapter = RicE2Adapter(cfg)
    loop = XappLoop(cfg, adapter, out_dir=Path(args.out),
                    log=lambda s: print(s, flush=True))
    loop.start()
    print(f"[xapp] mode={cfg.mode} actuator={cfg.e2.actuator} "
          f"target={cfg.priority_target_mbps:.2f} Mb/s ue_slice={cfg.ue_slice}", flush=True)

    def _stop(*_: object) -> None:
        if loop.periods:
            print(f"[xapp] KPM period: mean={statistics.mean(loop.periods):.3f}s "
                  f"median={statistics.median(loop.periods):.3f}s n={len(loop.periods)}",
                  flush=True)
        adapter.stop()

    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGQUIT):
        signal.signal(sig, _stop)
    adapter.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
