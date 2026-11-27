"""Real E2 adapter on top of the oran-sc-ric Python xApp library (AGPL-3.0).

Runs inside the slicing_xapp container, where the upstream library is at
/opt/slicing/lib (copied from upstream/oran-sc-ric/xApps/python/lib by the
Dockerfile) and the O-RAN SC xapp-frame-py + RMR are installed by the base image.

Library facts this relies on (oran-sc-ric 621ade2):
  * xAppBase.__init__(config, http_server_port, rmr_port); xAPP_IP is hard-coded 10.0.2.20.
  * @xAppBase.start_function runs the decorated method in a thread and the RMR
    receive loop (_run) in the calling thread.
  * e2sm_kpm.subscribe_report_service_style_4(node, period_ms, matchingUeConds,
    metric_names, granul_ms, callback); callback(agent, sub_id, hdr, msg).
  * e2sm_kpm.extract_meas_data(msg) -> {"ueMeasData": {...}} for indication format 3.
  * e2sm_ccc._build_ric_control_request(hdr, msg, ack) frames an E2AP RIC Control Request.
  * e2sm_rc.e2sm_rc_compiler.pack_ric_control_header_f1 / pack_ric_control_msg, and
    e2sm_rc._build_ric_control_request.
  * rmr_send(node, payload, 12040) sends RIC_CONTROL_REQ (routes.rtg: 12040 -> e2term).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from typing import Any

from xapp.adapters import e2msgs
from xapp.adapters.base import ReportCallback
from xapp.config import XappConfig
from xapp.model import SlicePolicy

RIC_CONTROL_REQ = 12040


class RicE2Adapter:
    def __init__(self, cfg: XappConfig, http_port: int = 8090, rmr_port: int = 4560):
        from lib.xAppBase import xAppBase  # upstream library, only present in the container

        self.cfg = cfg
        self._cb: ReportCallback | None = None
        self._snssai = {cfg.priority.name: (cfg.priority.sst, cfg.priority.sd),
                        cfg.best_effort.name: (cfg.best_effort.sst, cfg.best_effort.sd)}
        adapter = self

        class _App(xAppBase):  # type: ignore[misc, valid-type]
            @xAppBase.start_function
            def start(self) -> None:
                e2 = adapter.cfg.e2
                self.e2sm_kpm.set_ran_func_id(e2.kpm_ran_func_id)
                self.e2sm_rc.set_ran_func_id(e2.rc_ran_func_id)
                self.e2sm_ccc.set_ran_func_id(e2.ccc_ran_func_id)
                print(f"[e2] subscribe KPM style 4 on {e2.e2_node_id}: {e2msgs.KPM_METRICS}",
                      flush=True)
                self.e2sm_kpm.subscribe_report_service_style_4(
                    e2.e2_node_id, e2.report_period_ms, e2msgs.ALL_UES_COND,
                    list(e2msgs.KPM_METRICS), e2.granul_period_ms, adapter._on_indication)
                while self.running:
                    time.sleep(0.5)

        self._app = _App("", http_port, rmr_port)
        self._lock = threading.Lock()

    # ---- KPM ----------------------------------------------------------------------
    def subscribe_kpm(self, on_report: ReportCallback) -> None:
        self._cb = on_report

    def _on_indication(self, agent: str, sub_id: Any, hdr: Any, msg: Any) -> None:
        meas = self._app.e2sm_kpm.extract_meas_data(msg)
        report = e2msgs.parse_ue_meas_data(meas, t=time.time())
        if self._cb:
            with self._lock:
                self._cb(report)

    # ---- control --------------------------------------------------------------------
    def send_slice_policy(self, policies: Sequence[SlicePolicy]) -> None:
        e2 = self.cfg.e2
        if e2.actuator == "ccc":
            hdr, msg = e2msgs.ccc_policy_ratio(policies, self._snssai, e2.plmn, e2.nr_cell_id_hex)
            payload = self._app.e2sm_ccc._build_ric_control_request(hdr, msg, 1)
            self._app.rmr_send(e2.e2_node_id, payload, RIC_CONTROL_REQ, retries=1)
            return
        rc = self._app.e2sm_rc
        for ue_id, pol in e2msgs.rc_per_ue_policies(policies, self.cfg.ue_slice):
            sst, sd = self._snssai[pol.slice]
            ue = ("gNB-DU-UEID", {"gNB-CU-UE-F1AP-ID": ue_id})
            hdr = rc.e2sm_rc_compiler.pack_ric_control_header_f1(
                style_type=2, control_action_id=6, ue_id_tuple=ue)
            msg = rc.e2sm_rc_compiler.pack_ric_control_msg(
                e2msgs.rc_slice_quota_params(pol, sst, sd, e2.plmn))
            payload = rc._build_ric_control_request(hdr, msg, 1)
            self._app.rmr_send(e2.e2_node_id, payload, RIC_CONTROL_REQ, retries=1)

    def run(self) -> None:
        self._app.start()

    def stop(self) -> None:
        self._app.stop()
