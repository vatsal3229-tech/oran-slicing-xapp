"""Testbed orchestration with a fake runner and clock (runs anywhere, no sudo)."""

from __future__ import annotations

import signal
from pathlib import Path

import pytest

from testbed import config as cfgmod
from testbed import logpatterns as lp
from testbed.e2guard import remaining_wait
from testbed.orchestrator import StepFailed, Testbed
from testbed.runfolder import State
from testbed.runtime import Result, SudoRequired

ROOT = Path(__file__).resolve().parents[1]

# Log lines rebuilt from the upstream format strings cited in testbed/logpatterns.py.
GNB_OK = ("N2: Connection to AMF on 10.53.1.2:38412 completed\n"
          "2026-01-01T00:00:01 [CU-CP   ] [I] Connected to AMF. Supported PLMNs: 00101\n"
          "2026-01-01T00:00:01 [E2      ] [I] E2 Setup procedure successful.\n")
GNB_E2_TTW = ("Connected to AMF. Supported PLMNs: 00101\n"
              "[E2] [I] Received E2SetupFailure with Time to Wait IE. Reinitiating E2 setup in 60s (retry=1/5).\n"
              "[E2] [E] E2 Setup procedure failed.\n")
UE_OK = "RRC Connected\nPDU Session Establishment successful. IP: 10.45.1.2\n"
XAPP_OK = "RIC Indication Received from gnbd_001_001_00019b_0 for Subscription ID: 65\n"


class FakeClock:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t
        self.slept = 0.0

    def now(self) -> float:
        return self.t

    def sleep(self, s: float) -> None:
        self.t += s
        self.slept += s


class FakeRunner:
    """Records commands; spawned processes write scripted output to their log file."""

    def __init__(self, sudo: bool = True, logs: dict[str, list[str]] | None = None):
        self.sudo = sudo
        self.cmds: list[tuple[str, bool]] = []
        self.logs = logs or {}
        self.pid = 100
        self.live: dict[int, str] = {}
        self.containers_up = False
        self.netns: set[str] = set()

    def sudo_ok(self) -> bool:
        return self.sudo

    def run(self, cmd, *, sudo=False, timeout=60, cwd=None) -> Result:
        c = " ".join(cmd)
        self.cmds.append((c, sudo))
        if sudo and not self.sudo:
            raise SudoRequired([c])
        if cmd[:2] == ["docker", "inspect"]:
            return Result(0, "running|healthy\n") if self.containers_up else Result(1, "", "no such")
        if "up" in cmd and cmd[0] == "docker":
            self.containers_up = True
        if cmd[:3] == ["ip", "netns", "list"]:
            return Result(0, "".join(f"{n} (id: 0)\n" for n in self.netns))
        if cmd[:3] == ["ip", "netns", "add"]:
            self.netns.add(cmd[3])
        if "ping" in cmd:
            return Result(0, "3 packets transmitted, 3 received, 0% packet loss\n")
        if "addr" in cmd:
            return Result(0, "inet 10.45.1.2/24 scope global tun_srsue\n")
        return Result(0, "")

    def spawn(self, cmd, *, log_path: Path, sudo=False, cwd=None) -> int:
        self.cmds.append((" ".join(cmd), sudo))
        self.pid += 1
        name = log_path.stem.replace("_console", "")
        script = self.logs.get(name)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if script:
            log_path.write_text(script.pop(0) if len(script) > 1 else script[0], encoding="utf-8")
        else:
            log_path.write_text("", encoding="utf-8")
        self.live[self.pid] = name
        return self.pid

    def alive(self, pid: int) -> bool:
        return pid in self.live

    def stop(self, pid: int, *, sudo=False, sig=signal.SIGINT) -> None:
        self.cmds.append((f"stop {self.live.get(pid)} {int(sig)}", sudo))
        self.live.pop(pid, None)


@pytest.fixture
def cfg(tmp_path):
    c = cfgmod.load(ROOT / "configs/testbed/single_ue.yaml", root=ROOT)
    # binaries are not built in CI: point at files that exist
    from dataclasses import replace
    fake_bin = tmp_path / "bin"
    fake_bin.write_text("")
    return replace(c, gnb_bin=fake_bin, srsue_bin=fake_bin, runs_dir=tmp_path / "runs",
                   ric_compose=ROOT / "xapp/docker-compose.override.yml")


def make(cfg, runner, clock=None):
    out: list[str] = []
    tb = Testbed(cfg, runner, clock or FakeClock(), out=out.append)
    return tb, out


def test_profiles_load_and_validate():
    single = cfgmod.load(ROOT / "configs/testbed/single_ue.yaml", root=ROOT)
    two = cfgmod.load(ROOT / "configs/testbed/two_slices.yaml", root=ROOT)
    assert not single.multi_ue and two.multi_ue
    assert [u.slice for u in two.ues] == ["priority", "best_effort"]
    assert two.slices["best_effort"].sd == 2


def test_logpatterns_match_upstream_formats():
    assert lp.found(lp.GNB_N2_CONNECTED, GNB_OK)
    assert lp.found(lp.GNB_NG_SETUP_OK, GNB_OK) and lp.found(lp.E2_SETUP_OK, GNB_OK)
    assert lp.found(lp.E2_TIME_TO_WAIT, GNB_E2_TTW) and not lp.found(lp.E2_SETUP_OK, GNB_E2_TTW)
    assert lp.ue_ip(UE_OK + "PDU Session Establishment successful. IP: 10.45.1.9\n") == "10.45.1.9"
    assert lp.ue_ip("RRC Connected\n") is None
    m = lp.XAPP_INDICATION.search(XAPP_OK)
    assert m and m.group(2) == "65"


@pytest.mark.parametrize(("now", "disc", "ric", "want"), [
    (100, None, None, 0),        # never disconnected
    (100, 80, None, 40),         # 20 s ago -> 40 s left
    (100, 30, None, 0),          # window passed
    (100, 80, 90, 0),            # RIC recreated after the disconnect: no memory of it
    (100, 80, 70, 40),           # RIC older than the disconnect: still applies
])
def test_e2_guard(now, disc, ric, want):
    assert remaining_wait(now, disc, ric, 60) == want


def test_up_runs_components_in_order_and_checks_pass(cfg):
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": [XAPP_OK]})
    tb, _ = make(cfg, r)
    run = tb.up()
    cmds = [c.replace("\\", "/") for c, _ in r.cmds]
    first = lambda s: next(i for i, c in enumerate(cmds) if s in c)  # noqa: E731
    assert first("core/docker-compose.yml") < first("oran-slicing-xapp/xapp/docker-compose.override.yml")
    assert first("-c ") < first("ue_single_priority.conf")  # gNB before UE
    assert first("ip netns add ue1") < first("ue_single_priority.conf")
    assert first("route replace default") < first("kpm_mon_xapp.py")
    assert (run.configs / "gnb_overlay.yaml").exists()
    assert "gnb.log" in (run.configs / "gnb_overlay.yaml").read_text()
    results = tb.check()
    assert all(x.ok for x in results), [(x.name, x.detail) for x in results if not x.ok]
    kinds = [e["event"] for e in run.events()]
    assert kinds[0] == "up_begin" and "up_done" in kinds


def test_without_passwordless_sudo_prints_commands(cfg):
    tb, _ = make(cfg, FakeRunner(sudo=False))
    with pytest.raises(SudoRequired) as e:
        tb.up()
    assert any("ip netns add ue1" in c for c in e.value.commands)
    assert all(c.startswith("sudo ") for c in e.value.commands)


def test_e2_time_to_wait_fails_with_hint(cfg):
    tb, _ = make(cfg, FakeRunner(logs={"gnb": [GNB_E2_TTW]}))
    with pytest.raises(StepFailed, match="60 s"):
        tb.up()


def test_gnb_waits_out_e2_window_after_recent_down(cfg):
    clock = FakeClock()
    State(e2_disconnected_at=clock.now() - 15, ric_started_at=clock.now() - 500).save(
        cfg.runs_dir / ".state.json")
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": [XAPP_OK]})
    r.containers_up = True  # RIC still running from before, so the window applies
    tb, out = make(cfg, r, clock)
    tb.up()
    assert clock.slept >= 45
    assert any("E2 quirk" in s for s in out)


def test_xapp_restarted_when_no_indications(cfg):
    # first xApp start prints nothing, the restart gets indications
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": ["", XAPP_OK]})
    tb, _ = make(cfg, r)
    run = tb.up()
    assert tb.state.xapp_restarts == 1
    assert any(e["event"] == "xapp_restart" for e in run.events())
    assert any("pkill" in c for c, _ in r.cmds)


def test_xapp_gives_up_after_max_restarts(cfg):
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": [""]})
    tb, _ = make(cfg, r)
    with pytest.raises(StepFailed, match="no RIC indications"):
        tb.up()
    assert tb.state.xapp_restarts == cfg.xapp.max_restarts


def test_down_stops_in_reverse_order_and_records_e2_disconnect(cfg):
    clock = FakeClock()
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": [XAPP_OK]})
    tb, _ = make(cfg, r, clock)
    tb.up()
    tb.down()
    stops = [c for c, _ in r.cmds if c.startswith("stop ")]
    assert stops.index("stop ue1 2") < stops.index("stop gnb 2")
    st = State.load(cfg.runs_dir / ".state.json")
    assert st.e2_disconnected_at == pytest.approx(clock.now(), abs=30)
    assert any("compose" in c and " down" in c for c, _ in r.cmds)


def test_check_reports_failures(cfg):
    r = FakeRunner(logs={"gnb": [GNB_OK], "ue1": [UE_OK], "xapp": [XAPP_OK]})
    tb, _ = make(cfg, r)
    run = tb.up()
    run.log("ue1_console").write_text("RRC Connected\n", encoding="utf-8")
    failed = {x.name for x in tb.check() if not x.ok}
    assert any("attached" in n for n in failed)
