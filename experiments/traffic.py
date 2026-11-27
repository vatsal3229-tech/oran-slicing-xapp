"""iperf3 helpers for the real testbed.

Topology (srsRAN srsUE tutorial): iperf3 servers run on the host, which is
10.53.1.1 on the core's docker network; clients run inside each UE namespace.
We measure DOWNLINK, so clients use -R (server sends to the UE) over UDP at a
fixed bitrate (-b), which gives a controlled offered load per slice.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from testbed.runtime import Runner

BASE_PORT = 5201


@dataclass(frozen=True)
class Flow:
    ue_netns: str
    port: int
    start: float  # seconds after run start
    duration: float
    mbps: float


def client_cmd(f: Flow, server_ip: str) -> list[str]:
    return ["ip", "netns", "exec", f.ue_netns, "iperf3", "-c", server_ip, "-p", str(f.port),
            "-u", "-R", "-b", f"{f.mbps:.3f}M", "-t", str(max(1, round(f.duration))),
            "-i", "1", "--json"]


def server_cmd(port: int) -> list[str]:
    return ["iperf3", "-s", "-p", str(port), "-i", "1"]


def received_mbps(iperf_json: str) -> float | None:
    """Receiver-side mean bitrate of a UDP -R test (end.sum.bits_per_second)."""
    try:
        d = json.loads(iperf_json)
        return float(d["end"]["sum"]["bits_per_second"]) / 1e6
    except (ValueError, KeyError, TypeError):
        return None


def run_flows(r: Runner, flows: Sequence[Flow], server_ip: str,
              out_dir: Path) -> list[threading.Thread]:
    """Start each flow at its start time (threads). Results -> out_dir/iperf_<ns>_<start>.json."""
    t0 = time.monotonic()
    threads = []

    def one(f: Flow) -> None:
        delay = f.start - (time.monotonic() - t0)
        if delay > 0:
            time.sleep(delay)
        res = r.run(client_cmd(f, server_ip), sudo=True, timeout=f.duration + 30)
        (out_dir / f"iperf_{f.ue_netns}_{int(f.start):04d}.json").write_text(
            res.stdout or res.stderr, encoding="utf-8")

    for f in flows:
        th = threading.Thread(target=one, args=(f,), daemon=True)
        th.start()
        threads.append(th)
    return threads
