"""Append-only JSONL logs: every control action with its trigger, and every KPM tick."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from xapp.model import Decision, Tick


class JsonlLog:
    def __init__(self, path: Path | None):
        self.path = path
        self.records: list[dict[str, Any]] = []  # kept in memory too (tests, reports)
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, rec: dict[str, Any]) -> None:
        self.records.append(rec)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")


def decision_record(d: Decision, sent_ok: bool, error: str = "") -> dict[str, Any]:
    rec = asdict(d)
    rec["policies"] = [asdict(p) for p in d.policies]
    rec["sent_ok"] = sent_ok
    if error:
        rec["error"] = error
    return rec


def tick_record(t: Tick, min_ratio: int) -> dict[str, Any]:
    return {
        "t": t.t,
        "min_ratio": min_ratio,
        **{f"{n}_mbps": round(s.dl_mbps, 4) for n, s in t.slices.items()},
        **{f"{n}_prb": round(s.prb_used, 2) for n, s in t.slices.items()},
    }


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
