"""Traffic scenarios (experiments/scenarios/*.yaml).

Rates are FRACTIONS OF THE CALIBRATED CELL CAPACITY, not Mb/s. ZMQ throughput
depends on the host CPU, so absolute targets would be meaningless; the same
scenario file therefore works on any host and in the simulator.

  name: bursty_priority
  duration_s: 120
  fixed_min_ratio: 30          # PRB split used by the fixed-split baseline
  traffic:
    priority:
      - {kind: onoff, start: 10, end: 120, rate: 0.6, on_s: 10, off_s: 15}
    best_effort:
      - {kind: constant, start: 0, end: 120, rate: 1.2}
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SLICES = ("priority", "best_effort")


@dataclass(frozen=True)
class Segment:
    kind: str  # constant | onoff
    start: float
    end: float
    rate: float  # fraction of capacity while on
    on_s: float = 0.0
    off_s: float = 0.0

    def rate_at(self, t: float) -> float:
        if not (self.start <= t < self.end):
            return 0.0
        if self.kind == "constant":
            return self.rate
        period = self.on_s + self.off_s
        return self.rate if (t - self.start) % period < self.on_s else 0.0

    def on_intervals(self) -> list[tuple[float, float]]:
        if self.kind == "constant":
            return [(self.start, self.end)]
        out, t = [], self.start
        while t < self.end:
            out.append((t, min(t + self.on_s, self.end)))
            t += self.on_s + self.off_s
        return out


@dataclass(frozen=True)
class Scenario:
    name: str
    duration_s: float
    fixed_min_ratio: int
    traffic: dict[str, tuple[Segment, ...]]
    description: str = ""
    # Optional, SIMULATOR ONLY: per-slice channel efficiency multipliers over time,
    # e.g. the priority UE moving away from the cell. {slice: ((start, end, factor), ...)}
    channel: dict[str, tuple[tuple[float, float, float], ...]] = field(default_factory=dict)

    def channel_factor(self, slice_name: str, t: float) -> float:
        f = 1.0
        for a, b, k in self.channel.get(slice_name, ()):
            if a <= t < b:
                f *= k
        return f

    def offered(self, slice_name: str, t: float) -> float:
        return sum(s.rate_at(t) for s in self.traffic.get(slice_name, ()))

    def on_intervals(self, slice_name: str) -> list[tuple[float, float]]:
        """Merged [start, end) intervals where the slice offers traffic."""
        iv = sorted(i for s in self.traffic.get(slice_name, ()) for i in s.on_intervals())
        merged: list[tuple[float, float]] = []
        for a, b in iv:
            if merged and a <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        return merged

    def onsets(self, slice_name: str) -> list[float]:
        """Times where the slice goes from no traffic to traffic (reaction-time anchors)."""
        return [a for a, _ in self.on_intervals(slice_name)]


def _segment(d: dict[str, Any]) -> Segment:
    seg = Segment(kind=d["kind"], start=float(d["start"]), end=float(d["end"]),
                  rate=float(d["rate"]), on_s=float(d.get("on_s", 0)), off_s=float(d.get("off_s", 0)))
    if seg.kind not in ("constant", "onoff"):
        raise ValueError(f"unknown segment kind {seg.kind!r}")
    if seg.kind == "onoff" and (seg.on_s <= 0 or seg.off_s < 0):
        raise ValueError("onoff needs on_s > 0 and off_s >= 0")
    if seg.end <= seg.start or seg.rate < 0:
        raise ValueError(f"bad segment {d}")
    return seg


def from_dict(d: dict[str, Any]) -> Scenario:
    traffic = {k: tuple(_segment(s) for s in v) for k, v in d.get("traffic", {}).items()}
    for k in traffic:
        if k not in SLICES:
            raise ValueError(f"unknown slice {k!r}")
    channel = {k: tuple((float(c["start"]), float(c["end"]), float(c["factor"])) for c in v)
               for k, v in d.get("channel", {}).items()}
    for k, v in channel.items():
        if k not in SLICES or any(f <= 0 for _, _, f in v):
            raise ValueError(f"bad channel entry for {k!r}")
    return Scenario(name=d["name"], duration_s=float(d["duration_s"]),
                    fixed_min_ratio=int(d.get("fixed_min_ratio", 0)), traffic=traffic,
                    description=d.get("description", ""), channel=channel)


def load(path: Path) -> Scenario:
    return from_dict(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def load_all(directory: Path) -> list[Scenario]:
    return [load(p) for p in sorted(Path(directory).glob("*.yaml"))]
