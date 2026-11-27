"""Timestamped run folders and the persistent testbed state file.

runs/
  .state.json            what is running now + E2 timing (survives between CLI calls)
  LATEST                 name of the most recent run folder
  20261127-153000/
    events.jsonl         one JSON object per orchestration event
    configs/             exact copies of every config used
    logs/                gnb.log, ue1.log, broker.log, xapp.log, docker-*.log, ...
    versions.txt
"""

from __future__ import annotations

import json
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class State:
    run: str | None = None
    pids: dict[str, int] = field(default_factory=dict)  # component -> pid
    sudo_pids: list[str] = field(default_factory=list)  # components started with sudo
    e2_disconnected_at: float | None = None  # when the gNB (E2 agent) last stopped
    ric_started_at: float | None = None  # when the RIC containers were (re)created
    xapp_restarts: int = 0

    @classmethod
    def load(cls, path: Path) -> State:
        if not path.exists():
            return cls()
        return cls(**json.loads(path.read_text(encoding="utf-8")))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")


class RunFolder:
    def __init__(self, path: Path):
        self.path = path
        self.logs = path / "logs"
        self.configs = path / "configs"

    @classmethod
    def create(cls, runs_dir: Path, now: float, suffix: str = "") -> RunFolder:
        name = time.strftime("%Y%m%d-%H%M%S", time.localtime(now)) + (f"-{suffix}" if suffix else "")
        p = runs_dir / name
        i = 1
        while p.exists():
            p = runs_dir / f"{name}.{i}"
            i += 1
        rf = cls(p)
        rf.logs.mkdir(parents=True)
        rf.configs.mkdir()
        (runs_dir / "LATEST").write_text(p.name, encoding="utf-8")
        return rf

    @classmethod
    def latest(cls, runs_dir: Path) -> RunFolder | None:
        f = runs_dir / "LATEST"
        if not f.exists():
            return None
        p = runs_dir / f.read_text(encoding="utf-8").strip()
        return cls(p) if p.exists() else None

    def log(self, name: str) -> Path:
        return self.logs / f"{name}.log"

    def copy_config(self, src: Path) -> Path:
        dst = self.configs / src.name
        shutil.copy2(src, dst)
        return dst

    def write(self, name: str, text: str) -> Path:
        p = self.path / name
        p.write_text(text, encoding="utf-8")
        return p

    def event(self, now: float, kind: str, **data: Any) -> None:
        rec = {"t": round(now, 3), "event": kind, **data}
        with open(self.path / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")

    def events(self) -> list[dict[str, Any]]:
        p = self.path / "events.jsonl"
        if not p.exists():
            return []
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line]
