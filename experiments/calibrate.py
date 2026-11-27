"""Measure the maximum DL cell throughput of THIS testbed (ZMQ throughput depends on the host).

Needs the two_slices testbed up (python -m testbed --profile configs/testbed/two_slices.yaml up)
with no traffic running. Offers far more than the cell can carry and records what arrives:
  1. ue1 alone (priority slice)       2. ue2 alone (best effort)       3. both at once (sum)
Capacity = the median of the three measurements (they should agree; if they do not, the
spread is printed so you can look at why before trusting the targets).

  python -m experiments.calibrate --offered-mbps 100 --seconds 30
Writes results/testbed/calibration.json. Scenario rates are fractions of this number.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

from experiments import traffic
from testbed.runtime import RealRunner


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--offered-mbps", type=float, default=100.0)
    ap.add_argument("--seconds", type=int, default=30)
    ap.add_argument("--server-ip", default="10.53.1.1")
    ap.add_argument("--out", default="results/testbed/calibration.json")
    a = ap.parse_args(argv)
    r = RealRunner()
    servers = [r.spawn(traffic.server_cmd(traffic.BASE_PORT + i), log_path=Path(f"runs/iperf_s{i}.log"))
               for i in range(2)]
    time.sleep(1)
    out_dir = Path(a.out).parent / "calibration_raw"
    out_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, float | None] = {}
    try:
        for label, nss in (("ue1_alone", ["ue1"]), ("ue2_alone", ["ue2"]), ("both", ["ue1", "ue2"])):
            flows = [traffic.Flow(ns, traffic.BASE_PORT + i, 0, a.seconds, a.offered_mbps / len(nss))
                     for i, ns in enumerate(nss)]
            d = out_dir / label
            d.mkdir(exist_ok=True)
            for th in traffic.run_flows(r, flows, a.server_ip, d):
                th.join()
            vals = [traffic.received_mbps(p.read_text(encoding="utf-8")) for p in sorted(d.glob("*.json"))]
            results[label] = sum(v for v in vals if v is not None) if all(v is not None for v in vals) else None
            print(f"{label}: {results[label]} Mb/s")
            time.sleep(3)
    finally:
        for pid in servers:
            r.stop(pid)
    good = [v for v in results.values() if v]
    if not good:
        print("no valid measurement; check iperf3 output in", out_dir)
        return 1
    cap = statistics.median(good)
    rec = {"capacity_mbps": round(cap, 3), "measurements_mbps": results,
           "offered_mbps": a.offered_mbps, "seconds": a.seconds,
           "spread": round((max(good) - min(good)) / cap, 3),
           "measured_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    Path(a.out).write_text(json.dumps(rec, indent=2), encoding="utf-8")
    print(json.dumps(rec, indent=2))
    print("Now set controller.cell_capacity_mbps (or let run_testbed.py patch it from this file).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
