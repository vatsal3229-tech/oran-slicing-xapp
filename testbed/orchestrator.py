"""Bring the testbed up in the right order, check it, and tear it down.

Order (and why):
  1. 5G core (Open5GS)  - the gNB needs an AMF for NG Setup.
  2. Near-RT RIC        - the gNB's E2 agent connects at start-up.
  3. gNB                - waits for NG Setup + E2 Setup. Guarded by the 60 s E2 rule.
  4. UEs                - one srsUE per network namespace.
  5. ZMQ broker         - multi-UE only; the srsRAN tutorial says gNB and ALL UEs must
                          be running before the GNU Radio broker starts.
  6. routes             - default route inside each UE netns, host route to UE subnet.
  7. xApp               - example KPM monitor (Phase 1) or the slicing xApp (Phase 3).
                          Restarted if no RIC indications arrive (known quirk).
"""

from __future__ import annotations

import signal
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from testbed import logpatterns as lp
from testbed.config import TestbedConfig, UeCfg
from testbed.e2guard import remaining_wait
from testbed.runfolder import RunFolder, State
from testbed.runtime import Clock, Runner, SudoRequired, fmt_cmd, read_text, wait_until


class StepFailed(RuntimeError):
    pass


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""


class Testbed:
    __test__ = False  # not a pytest test class
    def __init__(self, cfg: TestbedConfig, runner: Runner, clock: Clock,
                 out: Callable[[str], None] = print):
        self.cfg = cfg
        self.r = runner
        self.clock = clock
        self.out = out
        self.state_path = cfg.runs_dir / ".state.json"
        self.state = State.load(self.state_path)
        self.run: RunFolder | None = None

    # ---------------------------------------------------------------- helpers
    def _event(self, kind: str, **data: object) -> None:
        if self.run:
            self.run.event(self.clock.now(), kind, **data)

    def _save(self) -> None:
        self.state.save(self.state_path)

    def _compose_ric(self, *args: str) -> list[str]:
        return ["docker", "compose", "-f", str(self.cfg.ric_compose), "-f",
                str(self.cfg.ric_override), *args]

    def _compose_core(self, *args: str) -> list[str]:
        return ["docker", "compose", "-f", str(self.cfg.core_compose), *args]

    def _must(self, cmd: list[str], what: str, *, sudo: bool = False, timeout: float = 600,
              cwd: Path | None = None) -> str:
        res = self.r.run(cmd, sudo=sudo, timeout=timeout, cwd=cwd)
        if not res.ok:
            raise StepFailed(f"{what} failed ({res.returncode}): {fmt_cmd(cmd, sudo)}\n"
                             f"{res.stderr.strip() or res.stdout.strip()}")
        return res.stdout

    def container_status(self, name: str) -> tuple[str, str]:
        """(state, health) of a container, e.g. ('running', 'healthy'); ('', '') if absent."""
        res = self.r.run(["docker", "inspect", "-f",
                          "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}",
                          name], timeout=15)
        if not res.ok:
            return "", ""
        state, _, health = res.stdout.strip().partition("|")
        return state, health

    def _follow_docker_logs(self, container: str) -> None:
        assert self.run
        pid = self.r.spawn(["docker", "logs", "-f", "--timestamps", container],
                           log_path=self.run.log(f"docker-{container}"))
        self.state.pids[f"dockerlogs:{container}"] = pid

    def _spawn(self, name: str, cmd: list[str], *, sudo: bool, cwd: Path | None = None) -> int:
        assert self.run
        pid = self.r.spawn(cmd, log_path=self.run.log(f"{name}_console"), sudo=sudo, cwd=cwd)
        self.state.pids[name] = pid
        if sudo and name not in self.state.sudo_pids:
            self.state.sudo_pids.append(name)
        self._save()
        self._event("spawn", component=name, pid=pid, cmd=fmt_cmd(cmd, sudo))
        return pid

    def _console(self, name: str) -> str:
        assert self.run
        return read_text(self.run.log(f"{name}_console"))

    def gnb_text(self) -> str:
        assert self.run
        return read_text(self.run.log("gnb")) + read_text(self.run.log("gnb_console"))

    # -------------------------------------------------------------- preflight
    def preflight(self) -> None:
        missing = [str(p) for p in (self.cfg.gnb_bin, self.cfg.srsue_bin, self.cfg.ric_compose,
                                    self.cfg.gnb_config, *(u.config for u in self.cfg.ues))
                   if not p.exists()]
        if missing:
            raise StepFailed("missing files (run scripts/fetch_upstream.sh and "
                             "scripts/build_upstream.sh):\n  " + "\n  ".join(missing))
        if not self.r.sudo_ok():
            raise SudoRequired(self.sudo_commands())

    def sudo_commands(self) -> list[str]:
        """Commands that need root, printed when passwordless sudo is not set up."""
        cmds = [f"ip netns add {u.netns}" for u in self.cfg.ues]
        cmds.append(f"{self.cfg.gnb_bin} -c <run>/configs/{self.cfg.gnb_config.name} "
                    f"-c <run>/configs/gnb_overlay.yaml")
        cmds += [f"{self.cfg.srsue_bin} <run>/configs/{u.config.name} ..." for u in self.cfg.ues]
        return ["sudo " + c for c in cmds]

    # --------------------------------------------------------------------- up
    def up(self) -> RunFolder:
        self.preflight()
        self.run = RunFolder.create(self.cfg.runs_dir, self.clock.now(), self.cfg.name)
        self.state.run = self.run.path.name
        self.state.pids = {}
        self.state.sudo_pids = []
        self.state.xapp_restarts = 0
        self._save()
        self.out(f"run folder: {self.run.path}")
        self._event("up_begin", profile=self.cfg.name)
        self.write_versions()
        self.start_core()
        self.start_ric()
        self.start_gnb()
        self.start_ues()
        if self.cfg.multi_ue:
            self.start_broker()
        self.wait_ues()
        self.setup_routes()
        if self.cfg.xapp.mode != "none":
            self.start_xapp()
        self._event("up_done")
        self.out("testbed is up")
        return self.run

    def write_versions(self) -> None:
        assert self.run
        lines = []
        for repo in sorted(p for p in (self.cfg.root / "upstream").glob("*") if (p / ".git").exists()):
            res = self.r.run(["git", "-C", str(repo), "rev-parse", "HEAD"], timeout=10)
            lines.append(f"{repo.name}: {res.stdout.strip()}")
        for cmd in (["uname", "-a"], ["gcc", "--version"], ["docker", "--version"],
                    ["docker", "compose", "version"], ["gnuradio-config-info", "--version"],
                    ["iperf3", "--version"]):
            res = self.r.run(cmd, timeout=10)
            first = (res.stdout or res.stderr).strip().splitlines()
            lines.append(f"{' '.join(cmd)}: {first[0] if first else 'n/a'}")
        self.run.write("versions.txt", "\n".join(lines) + "\n")

    def start_core(self) -> None:
        self.out("[1/7] 5G core (Open5GS)")
        self._must(self._compose_core("up", "-d", "--build"), "core compose up",
                   cwd=self.cfg.core_compose.parent)
        ok = wait_until(lambda: self.container_status(self.cfg.core_container)[1] == "healthy",
                        self.cfg.timeouts.core, self.clock, 2.0)
        self._follow_docker_logs(self.cfg.core_container)
        if not ok:
            raise StepFailed(f"core not healthy after {self.cfg.timeouts.core:.0f}s "
                             f"(see logs/docker-{self.cfg.core_container}.log)")
        self._event("ready", component="core")

    def start_ric(self) -> None:
        self.out("[2/7] Near-RT RIC (O-RAN SC, docker compose)")
        profile = "examples" if self.cfg.xapp.mode == "example" else "none"
        args = ["--profile", profile] if profile != "none" else []
        before = {c: self.container_status(c)[0] for c in self.cfg.ric_containers}
        self._must(self._compose_ric(*args, "up", "-d"), "RIC compose up", cwd=self.cfg.ric_dir)
        if any(s != "running" for s in before.values()):
            self.state.ric_started_at = self.clock.now()
            self._save()
        ok = wait_until(lambda: all(self.container_status(c)[0] == "running"
                                    for c in self.cfg.ric_containers),
                        self.cfg.timeouts.ric, self.clock, 2.0)
        for c in self.cfg.ric_containers:
            self._follow_docker_logs(c)
        if not ok:
            bad = [c for c in self.cfg.ric_containers if self.container_status(c)[0] != "running"]
            raise StepFailed(f"RIC containers not running: {bad}")
        self._event("ready", component="ric")

    def start_gnb(self) -> None:
        assert self.run
        self.out("[3/7] gNB (srsRAN Project, E2 agent on)")
        wait = remaining_wait(self.clock.now(), self.state.e2_disconnected_at,
                              self.state.ric_started_at, self.cfg.e2_reconnect_wait_s)
        if wait > 0:
            self.out(f"      E2 quirk: last E2 disconnect was <{self.cfg.e2_reconnect_wait_s:.0f}s "
                     f"ago, waiting {wait:.0f}s so E2 Setup is not rejected")
            self._event("e2_guard_wait", seconds=round(wait, 1))
            while wait > 0:
                step = min(10.0, wait)
                self.clock.sleep(step)
                wait -= step
                if wait > 0:
                    self.out(f"      ... {wait:.0f}s")
        base = self.run.copy_config(self.cfg.gnb_config)
        overlay = self.run.configs / "gnb_overlay.yaml"
        logs = self.run.logs
        overlay.write_text(yaml.safe_dump({
            "log": {"filename": str(logs / "gnb.log")},
            "pcap": {"e2ap_du_filename": str(logs / "gnb_du_e2ap.pcap"),
                     "e2ap_cu_cp_filename": str(logs / "gnb_cu_cp_e2ap.pcap"),
                     "e2ap_cu_up_filename": str(logs / "gnb_cu_up_e2ap.pcap"),
                     "mac_filename": str(logs / "gnb_mac.pcap"),
                     "ngap_filename": str(logs / "gnb_ngap.pcap")},
        }, sort_keys=False), encoding="utf-8")
        self._spawn("gnb", [str(self.cfg.gnb_bin), "-c", str(base), "-c", str(overlay)],
                    sudo=True, cwd=self.cfg.gnb_bin.parent)

        def ready() -> bool:
            t = self.gnb_text()
            if lp.found(lp.GNB_NG_SETUP_FAIL, t):
                raise StepFailed("gNB: NG Setup failed (check AMF address, PLMN/TAC, slices)")
            if lp.found(lp.E2_TIME_TO_WAIT, t) or lp.found(lp.E2_SETUP_FAIL, t):
                raise StepFailed("gNB: E2 Setup rejected by the RIC. If the gNB was restarted "
                                 "within 60 s, run `testbed down` and wait (E2 quirk).")
            if not self.r.alive(self.state.pids["gnb"]):
                raise StepFailed("gNB exited (see logs/gnb_console.log)")
            return lp.found(lp.GNB_NG_SETUP_OK, t) and lp.found(lp.E2_SETUP_OK, t)

        if not wait_until(ready, self.cfg.timeouts.gnb, self.clock):
            raise StepFailed("gNB: NG Setup and/or E2 Setup not seen in time")
        self._event("ready", component="gnb", ng_setup=True, e2_setup=True)

    def ensure_netns(self, ue: UeCfg) -> None:
        res = self.r.run(["ip", "netns", "list"], timeout=10)
        names = {line.split()[0] for line in res.stdout.splitlines() if line.strip()}
        if ue.netns not in names:
            self._must(["ip", "netns", "add", ue.netns], f"create netns {ue.netns}", sudo=True)
            self._event("netns_created", netns=ue.netns)

    def start_ues(self) -> None:
        assert self.run
        self.out(f"[4/7] {len(self.cfg.ues)} UE(s) (srsUE over ZMQ)")
        for ue in self.cfg.ues:
            self.ensure_netns(ue)
            conf = self.run.copy_config(ue.config)
            logs = self.run.logs
            self._spawn(ue.name, [str(self.cfg.srsue_bin), str(conf),
                                  f"--log.filename={logs / (ue.name + '.log')}",
                                  f"--pcap.mac_filename={logs / (ue.name + '_mac.pcap')}",
                                  f"--pcap.mac_nr_filename={logs / (ue.name + '_mac_nr.pcap')}",
                                  f"--pcap.nas_filename={logs / (ue.name + '_nas.pcap')}"],
                        sudo=True, cwd=self.cfg.srsue_bin.parent)

    def start_broker(self) -> None:
        b = self.cfg.broker
        assert b
        self.out("[5/7] ZMQ broker (GNU Radio, headless)")
        cmd = ["python3", str(self.cfg.broker_script), "--ues", str(b.ues),
               "--slow-down", str(b.slow_down)]
        if b.path_loss_db:
            cmd += ["--path-loss-db", *[str(x) for x in b.path_loss_db]]
        self._spawn("broker", cmd, sudo=False)

    def wait_ues(self) -> None:
        for ue in self.cfg.ues:
            def ready(ue: UeCfg = ue) -> bool:
                t = self._console(ue.name)
                m = lp.UE_PDU_REJECT.search(t)
                if m:
                    raise StepFailed(f"{ue.name}: PDU session rejected: {m.group(1)} "
                                     "(check slice SST/SD in subscriber DB, AMF and gNB)")
                if not self.r.alive(self.state.pids[ue.name]):
                    raise StepFailed(f"{ue.name} exited (see logs/{ue.name}_console.log)")
                return lp.found(lp.UE_RRC_CONNECTED, t) and lp.ue_ip(t) is not None

            if not wait_until(ready, self.cfg.timeouts.ue, self.clock):
                raise StepFailed(f"{ue.name}: no RRC Connected + PDU session in time")
            ip = lp.ue_ip(self._console(ue.name))
            self._event("ready", component=ue.name, ip=ip, slice=ue.slice)
            if ip != ue.ip:
                self.out(f"      note: {ue.name} got {ip}, profile expects {ue.ip}")

    def setup_routes(self) -> None:
        self.out("[6/7] routes (UE netns default route, host route to UE subnet)")
        for ue in self.cfg.ues:
            # srsRAN srsUE tutorial: ip netns exec ue1 ip route add default via 10.45.1.1 dev tun_srsue
            self._must(["ip", "netns", "exec", ue.netns, "ip", "route", "replace", "default",
                        "via", ue.gateway, "dev", "tun_srsue"], f"default route in {ue.netns}",
                       sudo=True)
        # Open5GS docker README: sudo ip ro add 10.45.0.0/16 via 10.53.1.2
        self._must(["ip", "route", "replace", self.cfg.ue_subnet, "via", self.cfg.core_ip],
                   "host route to UE subnet", sudo=True)
        self._event("routes_ok")

    # ------------------------------------------------------------------- xApp
    def _xapp_text(self) -> str:
        assert self.run
        if self.cfg.xapp.mode == "slicing":
            res = self.r.run(["docker", "logs", "slicing_xapp"], timeout=15)
            return res.stdout + res.stderr
        return self._console("xapp")

    def _xapp_has_indications(self) -> bool:
        pat = lp.SLICING_XAPP_REPORT if self.cfg.xapp.mode == "slicing" else lp.XAPP_INDICATION
        return lp.found(pat, self._xapp_text())

    def _launch_xapp(self) -> None:
        if self.cfg.xapp.mode == "slicing":
            # The slicing xApp image is built FROM the upstream python_xapp_runner image.
            self._must(self._compose_ric("--profile", "examples", "build", "python_xapp_runner"),
                       "build python_xapp_runner base image", cwd=self.cfg.ric_dir)
            self.xapp_out_dir().mkdir(parents=True, exist_ok=True)
            self._must(self._compose_ric("--profile", "slicing", "up", "-d", "--build",
                                         "slicing_xapp"), "slicing xApp up", cwd=self.cfg.ric_dir)
            self._follow_docker_logs("slicing_xapp")
        else:
            cmd = self._compose_ric("exec", "-T", "python_xapp_runner", *self.cfg.xapp.example_cmd)
            self._spawn("xapp", cmd, sudo=False, cwd=self.cfg.ric_dir)

    def _restart_xapp(self) -> None:
        if self.cfg.xapp.mode == "slicing":
            self._must(["docker", "restart", "slicing_xapp"], "restart slicing xApp")
        else:
            self.stop_example_xapp()
            self._launch_xapp()

    def xapp_out_dir(self) -> Path:
        """Bind-mounted into the slicing xApp container (decision log, KPM trace)."""
        return self.cfg.runs_dir / "xapp_out"

    def collect_xapp_output(self) -> None:
        if not self.run or not self.xapp_out_dir().exists():
            return
        dst = self.run.path / "xapp"
        dst.mkdir(exist_ok=True)
        for f in self.xapp_out_dir().iterdir():
            if f.is_file():
                f.replace(dst / f.name)

    def stop_example_xapp(self) -> None:
        pid = self.state.pids.pop("xapp", None)
        if pid is not None:
            self.r.stop(pid, sig=signal.SIGINT)
        if self.cfg.xapp.example_cmd:
            script = Path(self.cfg.xapp.example_cmd[0]).name
            self.r.run(["docker", "exec", "python_xapp_runner", "pkill", "-INT", "-f", script],
                       timeout=15)

    def start_xapp(self) -> None:
        self.out(f"[7/7] xApp ({self.cfg.xapp.mode})")
        self._launch_xapp()
        # Known quirk (oran-sc-ric README): "sometimes the xApp needs to be restarted to
        # correctly receive and display the content of the RIC_INDICATION messages".
        while True:
            if wait_until(self._xapp_has_indications, self.cfg.xapp.indication_timeout_s,
                          self.clock):
                self._event("ready", component="xapp", restarts=self.state.xapp_restarts)
                return
            if self.state.xapp_restarts >= self.cfg.xapp.max_restarts:
                raise StepFailed(f"xApp: no RIC indications after {self.state.xapp_restarts} "
                                 "restarts")
            self.state.xapp_restarts += 1
            self._save()
            self.out(f"      no RIC indications within {self.cfg.xapp.indication_timeout_s:.0f}s, "
                     f"restarting xApp ({self.state.xapp_restarts}/{self.cfg.xapp.max_restarts})")
            self._event("xapp_restart", n=self.state.xapp_restarts)
            self._restart_xapp()

    # ------------------------------------------------------------------ check
    def attach_run(self) -> RunFolder:
        if self.run is None:
            name = self.state.run
            self.run = (RunFolder(self.cfg.runs_dir / name) if name
                        else RunFolder.latest(self.cfg.runs_dir))
        if self.run is None:
            raise StepFailed("no run found; run `testbed up` first")
        return self.run

    def check(self) -> list[CheckResult]:
        self.attach_run()
        res: list[CheckResult] = []
        st, health = self.container_status(self.cfg.core_container)
        res.append(CheckResult("core up (Open5GS)", st == "running" and health == "healthy",
                               f"{st or 'absent'}/{health or '-'}"))
        bad = [c for c in self.cfg.ric_containers if self.container_status(c)[0] != "running"]
        res.append(CheckResult("RIC containers running", not bad,
                               "all running" if not bad else f"not running: {bad}"))
        g = self.gnb_text()
        res.append(CheckResult("gNB NG Setup with AMF", lp.found(lp.GNB_NG_SETUP_OK, g),
                               "'Connected to AMF' in gnb.log"))
        e2_ok = lp.found(lp.E2_SETUP_OK, g)
        hint = "'E2 Setup procedure successful.' in gnb.log"
        if not e2_ok and lp.found(lp.E2_TIME_TO_WAIT, g):
            hint = "RIC answered E2SetupFailure+TimeToWait: gNB reconnected within 60 s"
        res.append(CheckResult("gNB E2 Setup with RIC", e2_ok, hint))
        for ue in self.cfg.ues:
            t = self._console(ue.name)
            ip = lp.ue_ip(t)
            attached = lp.found(lp.UE_RRC_CONNECTED, t) and ip is not None
            res.append(CheckResult(f"{ue.name} attached + PDU session ({ue.slice})", attached,
                                   f"IP {ip}" if ip else "no PDU session line"))
            tun = self.r.run(["ip", "netns", "exec", ue.netns, "ip", "-4", "addr", "show",
                              "tun_srsue"], sudo=True, timeout=10)
            has_ip = tun.ok and ip is not None and ip in tun.stdout
            res.append(CheckResult(f"{ue.name} tun_srsue has IP in netns {ue.netns}", has_ip,
                                   "ok" if has_ip else (tun.stderr.strip() or "missing")))
            ping = self.r.run(["ip", "netns", "exec", ue.netns, "ping", "-c", "3", "-W", "2",
                               ue.gateway], sudo=True, timeout=20)
            res.append(CheckResult(f"{ue.name} ping {ue.gateway} through tunnel", ping.ok,
                                   _ping_summary(ping.stdout)))
        if self.cfg.xapp.mode != "none":
            res.append(CheckResult(f"xApp ({self.cfg.xapp.mode}) receives RIC indications",
                                   self._xapp_has_indications(),
                                   f"restarts so far: {self.state.xapp_restarts}"))
        if self.run:
            self._event("check", results={r.name: r.ok for r in res})
        return res

    # ------------------------------------------------------------------- down
    def down(self, keep_core: bool = False, keep_ric: bool = False) -> None:
        if self.state.run:
            self.run = RunFolder(self.cfg.runs_dir / self.state.run)
            if not self.run.path.exists():
                self.run = None
        self._event("down_begin")
        if self.cfg.xapp.mode == "slicing":
            self.r.run(self._compose_ric("--profile", "slicing", "stop", "slicing_xapp"),
                       timeout=60, cwd=self.cfg.ric_dir)
            self.collect_xapp_output()
        else:
            self.stop_example_xapp()
        for name in ["broker", *[u.name for u in reversed(self.cfg.ues)], "gnb"]:
            pid = self.state.pids.pop(name, None)
            if pid is None:
                continue
            sudo = name in self.state.sudo_pids
            self.out(f"stopping {name} (pid {pid})")
            self.r.stop(pid, sudo=sudo, sig=signal.SIGINT)
            if not wait_until(lambda pid=pid: not self.r.alive(pid), 15, self.clock):
                self.r.stop(pid, sudo=sudo, sig=signal.SIGKILL)
            if name == "gnb":
                self.state.e2_disconnected_at = self.clock.now()
                self._event("e2_disconnected")
        for name in [k for k in self.state.pids if k.startswith("dockerlogs:")]:
            self.r.stop(self.state.pids.pop(name), sig=signal.SIGTERM)
        if not keep_ric:
            self.r.run(self._compose_ric("--profile", "examples", "--profile", "slicing", "down"),
                       timeout=120, cwd=self.cfg.ric_dir)
        if not keep_core:
            self.r.run(self._compose_core("down"), timeout=120, cwd=self.cfg.core_compose.parent)
        self.state.sudo_pids = []
        self._save()
        self._event("down_done", keep_core=keep_core, keep_ric=keep_ric)
        self.out("testbed is down")


def _ping_summary(stdout: str) -> str:
    for line in stdout.splitlines():
        if "packet loss" in line or "rtt" in line:
            return line.strip()
    return stdout.strip().splitlines()[-1] if stdout.strip() else "no output"
