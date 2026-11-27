"""testbed CLI:  up | check | down | logs | status

  python -m testbed up    --profile configs/testbed/single_ue.yaml
  python -m testbed check --profile configs/testbed/single_ue.yaml
  python -m testbed logs  gnb -n 50
  python -m testbed down
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from testbed import config as cfgmod
from testbed.orchestrator import StepFailed, Testbed
from testbed.runfolder import RunFolder, State
from testbed.runtime import RealClock, RealRunner, SudoRequired

DEFAULT_PROFILE = Path("configs/testbed/single_ue.yaml")


def _testbed(args: argparse.Namespace) -> Testbed:
    cfg = cfgmod.load(Path(args.profile), root=Path.cwd())
    return Testbed(cfg, RealRunner(), RealClock())


def cmd_up(args: argparse.Namespace) -> int:
    tb = _testbed(args)
    tb.up()
    return report(tb.check())


def cmd_check(args: argparse.Namespace) -> int:
    return report(_testbed(args).check())


def cmd_down(args: argparse.Namespace) -> int:
    _testbed(args).down(keep_core=args.keep_core, keep_ric=args.keep_ric)
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    cfg = cfgmod.load(Path(args.profile), root=Path.cwd())
    st = State.load(cfg.runs_dir / ".state.json")
    print(f"run: {st.run}\nprocesses: {st.pids}\n"
          f"e2_disconnected_at: {st.e2_disconnected_at}\nric_started_at: {st.ric_started_at}")
    return 0


def cmd_logs(args: argparse.Namespace) -> int:
    cfg = cfgmod.load(Path(args.profile), root=Path.cwd())
    run = RunFolder(cfg.runs_dir / args.run) if args.run else RunFolder.latest(cfg.runs_dir)
    if run is None or not run.path.exists():
        print("no run folder found", file=sys.stderr)
        return 1
    files = sorted(run.logs.glob("*.log"))
    if not args.component:
        print(f"{run.path}")
        for f in files:
            print(f"  {f.name:40s} {f.stat().st_size:>10d} B")
        return 0
    matches = [f for f in files if f.stem.startswith(args.component)]
    if not matches:
        print(f"no log for {args.component!r} in {run.logs}", file=sys.stderr)
        return 1
    for f in matches:
        print(f"==> {f}")
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        print("\n".join(lines[-args.lines:]))
    return 0


def report(results: list) -> int:
    width = max(len(r.name) for r in results)
    for r in results:
        print(f"  [{'PASS' if r.ok else 'FAIL'}] {r.name:<{width}}  {r.detail}")
    ok = all(r.ok for r in results)
    print("ALL CHECKS PASSED" if ok else "SOME CHECKS FAILED")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="testbed", description=__doc__.splitlines()[0])
    ap.add_argument("--profile", default=str(DEFAULT_PROFILE), help="testbed profile YAML")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("up", help="start core, RIC, gNB, UE(s), broker, xApp; then run checks")
    sub.add_parser("check", help="health checks for the running testbed")
    d = sub.add_parser("down", help="stop everything (reverse order)")
    d.add_argument("--keep-core", action="store_true")
    d.add_argument("--keep-ric", action="store_true",
                   help="keep the RIC running (next `up` then waits out the 60 s E2 window)")
    sub.add_parser("status", help="show tracked processes and E2 timing")
    lg = sub.add_parser("logs", help="list or tail logs of the latest (or given) run")
    lg.add_argument("component", nargs="?", help="e.g. gnb, ue1, broker, xapp, docker-ric_e2term")
    lg.add_argument("-n", "--lines", type=int, default=40)
    lg.add_argument("--run", help="run folder name under runs/")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    handlers = {"up": cmd_up, "check": cmd_check, "down": cmd_down, "logs": cmd_logs,
                "status": cmd_status}
    try:
        return handlers[args.cmd](args)
    except SudoRequired as e:
        print("These steps need root and passwordless sudo is not set up.\n"
              "Either run them yourself:\n  " + "\n  ".join(e.commands) +
              "\nor allow them via sudoers (see docs/DESIGN.md, 'sudo').", file=sys.stderr)
        return 2
    except StepFailed as e:
        print(f"FAILED: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
