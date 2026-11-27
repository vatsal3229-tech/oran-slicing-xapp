"""One KPM report in -> (maybe) one control action out.

Glue only: aggregation, controller and logging are separate pure modules, and
the E2 side is behind the adapter interface.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from pathlib import Path

from xapp import aggregate
from xapp.adapters.base import E2Adapter
from xapp.config import XappConfig
from xapp.controller import ControllerState, decide, policies_for
from xapp.decision_log import JsonlLog, decision_record, tick_record
from xapp.model import Decision, KpmReport, Tick


class XappLoop:
    def __init__(self, cfg: XappConfig, adapter: E2Adapter, out_dir: Path | None = None,
                 log: Callable[[str], None] = print, history_len: int = 120):
        self.cfg = cfg
        self.adapter = adapter
        self.log = log
        self.history: deque[Tick] = deque(maxlen=history_len)
        initial = cfg.fixed_min_ratio if cfg.mode == "fixed" else cfg.controller.min_floor
        self.state = ControllerState(min_ratio=initial)
        self.decisions = JsonlLog(out_dir / "decisions.jsonl" if out_dir else None)
        self.ticks = JsonlLog(out_dir / "kpm_ticks.jsonl" if out_dir else None)
        self._applied_initial = False
        self._last_t: float | None = None
        self.periods: list[float] = []  # measured KPM reporting intervals (s)

    def start(self) -> None:
        self.adapter.subscribe_kpm(self.on_report)

    def _apply_initial(self, t: float) -> None:
        """Push the starting policy so both modes begin from a known gNB state."""
        reason = "fixed split (baseline)" if self.cfg.mode == "fixed" else "initial policy"
        d = Decision(t=t, action="init", reason=reason, old_min_ratio=self.state.min_ratio,
                     new_min_ratio=self.state.min_ratio, policies=policies_for(self.state.min_ratio))
        self._send(d)
        self._applied_initial = True

    def _send(self, d: Decision) -> bool:
        try:
            self.adapter.send_slice_policy(d.policies)
        except Exception as e:  # logged, retried on the next decision
            self.decisions.write(decision_record(d, sent_ok=False, error=repr(e)))
            self.log(f"[ctl] send FAILED {d.action}: {e!r}")
            return False
        self.decisions.write(decision_record(d, sent_ok=True))
        self.log(f"[ctl] t={d.t:.1f} {d.action} min_ratio {d.old_min_ratio}->{d.new_min_ratio}: "
                 f"{d.reason} {d.trigger}")
        return True

    def on_report(self, report: KpmReport) -> Decision | None:
        if self._last_t is not None:
            self.periods.append(report.t - self._last_t)
        self._last_t = report.t
        missing = aggregate.unmapped_ues(report, self.cfg.ue_slice)
        if missing:
            self.log(f"[kpm] UEs not in ue_slice map (ignored): {missing}")
        tick = aggregate.to_tick(report, self.cfg.ue_slice, self.cfg.controller.cell_prbs)
        self.history.append(tick)
        self.ticks.write(tick_record(tick, self.state.min_ratio))
        pri = tick.slices["priority"]
        be = tick.slices["best_effort"]
        self.log(f"[kpm] report t={report.t:.1f} pri={pri.dl_mbps:.2f}Mb/s "
                 f"({pri.prb_used:.0f} PRB) be={be.dl_mbps:.2f}Mb/s ({be.prb_used:.0f} PRB) "
                 f"min_ratio={self.state.min_ratio}")
        if not self._applied_initial:
            self._apply_initial(report.t)
        if self.cfg.mode == "fixed":
            return None
        decision, new_state = decide(list(self.history), self.state, self.cfg.controller,
                                     self.cfg.priority_target_mbps)
        if decision is None:
            self.state = new_state
            return None
        if self._send(decision):
            self.state = new_state
        else:
            # keep the old ratio, but start the cooldown so we do not hammer a failing link
            self.state = ControllerState(min_ratio=self.state.min_ratio,
                                         last_action_t=decision.t,
                                         idle_count=new_state.idle_count)
        return decision
