"""Testbed profile (YAML) -> typed config objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class SliceCfg:
    name: str
    sst: int
    sd: int


@dataclass(frozen=True)
class UeCfg:
    name: str
    config: Path
    netns: str
    ip: str
    gateway: str
    slice: str


@dataclass(frozen=True)
class BrokerCfg:
    ues: int
    slow_down: float = 4.0
    path_loss_db: tuple[float, ...] = ()


@dataclass(frozen=True)
class XappCfg:
    mode: str = "example"  # example | slicing | none
    example_cmd: tuple[str, ...] = ()
    indication_timeout_s: float = 20.0
    max_restarts: int = 2


@dataclass(frozen=True)
class Timeouts:
    core: float = 240.0
    ric: float = 120.0
    gnb: float = 60.0
    ue: float = 90.0


@dataclass(frozen=True)
class TestbedConfig:
    name: str
    root: Path
    gnb_bin: Path
    srsue_bin: Path
    ric_dir: Path
    ric_compose: Path
    ric_override: Path
    core_compose: Path
    runs_dir: Path
    gnb_config: Path
    ues: tuple[UeCfg, ...]
    slices: dict[str, SliceCfg]
    broker: BrokerCfg | None = None
    broker_script: Path = Path("broker/zmq_broker.py")
    xapp: XappCfg = field(default_factory=XappCfg)
    timeouts: Timeouts = field(default_factory=Timeouts)
    e2_reconnect_wait_s: float = 60.0
    core_container: str = "open5gs_5gc"
    ric_containers: tuple[str, ...] = (
        "ric_dbaas", "ric_rtmgr_sim", "ric_submgr", "ric_e2term", "ric_appmgr", "ric_e2mgr",
    )
    ue_subnet: str = "10.45.0.0/16"
    core_ip: str = "10.53.1.2"
    host_ip_on_core_net: str = "10.53.1.1"

    @property
    def multi_ue(self) -> bool:
        return self.broker is not None


def _p(root: Path, v: str) -> Path:
    p = Path(v)
    return p if p.is_absolute() else root / p


def load(profile: Path, root: Path | None = None) -> TestbedConfig:
    """Load a testbed profile. Relative paths resolve against the repo root."""
    raw: dict[str, Any] = yaml.safe_load(Path(profile).read_text(encoding="utf-8"))
    root = root or Path(profile).resolve().parents[2]
    paths = raw["paths"]
    slices = {k: SliceCfg(k, int(v["sst"]), int(v["sd"])) for k, v in raw["slices"].items()}
    ues = tuple(
        UeCfg(
            name=u["name"],
            config=_p(root, u["config"]),
            netns=u["netns"],
            ip=u["ip"],
            gateway=u["gateway"],
            slice=u["slice"],
        )
        for u in raw["ues"]
    )
    for u in ues:
        if u.slice not in slices:
            raise ValueError(f"UE {u.name} uses unknown slice {u.slice!r}")
    b = raw.get("broker")
    broker = None
    if b:
        broker = BrokerCfg(int(b["ues"]), float(b.get("slow_down", 4.0)),
                           tuple(float(x) for x in b.get("path_loss_db", [])))
        if broker.ues != len(ues):
            raise ValueError("broker.ues must equal the number of UEs")
    elif len(ues) > 1:
        raise ValueError("more than one UE needs a broker section (GNU Radio ZMQ broker)")
    x = raw.get("xapp", {})
    xapp = XappCfg(
        mode=x.get("mode", "example"),
        example_cmd=tuple(x.get("example_cmd", [])),
        indication_timeout_s=float(x.get("indication_timeout_s", 20)),
        max_restarts=int(x.get("max_restarts", 2)),
    )
    if xapp.mode not in ("example", "slicing", "none"):
        raise ValueError(f"xapp.mode must be example|slicing|none, got {xapp.mode!r}")
    t = raw.get("timeouts", {})
    net = raw.get("network", {})
    return TestbedConfig(
        name=raw["name"],
        root=root,
        gnb_bin=_p(root, paths["gnb_bin"]),
        srsue_bin=_p(root, paths["srsue_bin"]),
        ric_dir=_p(root, paths["ric_dir"]),
        ric_compose=_p(root, paths["ric_compose"]),
        ric_override=_p(root, paths["ric_override"]),
        core_compose=_p(root, paths["core_compose"]),
        runs_dir=_p(root, paths.get("runs_dir", "runs")),
        broker_script=_p(root, paths.get("broker_script", "broker/zmq_broker.py")),
        gnb_config=_p(root, raw["gnb"]["config"]),
        ues=ues,
        slices=slices,
        broker=broker,
        xapp=xapp,
        timeouts=Timeouts(**{k: float(v) for k, v in t.items()}),
        e2_reconnect_wait_s=float(raw.get("e2", {}).get("reconnect_wait_s", 60)),
        ue_subnet=net.get("ue_subnet", "10.45.0.0/16"),
        core_ip=net.get("core_ip", "10.53.1.2"),
        host_ip_on_core_net=net.get("host_ip_on_core_net", "10.53.1.1"),
    )
