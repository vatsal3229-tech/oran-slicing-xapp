"""Pure builders/parsers for the E2SM payloads we send and receive.

Kept free of RMR/asn1 imports so they can be unit-tested anywhere. The field
names and structures were copied from, and checked against:

  KPM indication (format 3, report style 4): oran-sc-ric xApps/python/lib/e2sm_kpm_module.py
      _extract_content_ind_msg_f3 -> {"ueMeasData": {ue_id: {"measData": {metric: [v, ...]}}}}
  E2SM-CCC O-RRMPolicyRatio (JSON): oran-sc-ric lib/e2sm_ccc_module.py, and on the gNB side
      srsRAN_Project lib/asn1/e2sm/e2sm_ccc.cpp (snssai: "sst" int, "sd" 6-hex string) and
      lib/e2/e2sm/e2sm_ccc/e2sm_ccc_control_action_du_executor.cpp (one RRM policy group per
      configuration structure; only newValuesOfAttributes is used)
  E2SM-RC style 2 / action 6 RAN parameters 1..13: oran-sc-ric lib/e2sm_rc_module.py and
      srsRAN e2sm_rc_control_action_du_executor.cpp (parameter IDs, "ID 4 missing in the spec")
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from xapp.model import KpmReport, SlicePolicy, UeMeas

THP_DL = "DRB.UEThpDl"
PRB_USED_DL = "RRU.PrbUsedDl"
KPM_METRICS = (THP_DL, PRB_USED_DL)

# Matching condition used by kpm_mon_xapp.py for report style 4. Upstream comment:
# "currently only dummy condition that is always satisfied, useful to get IDs of all connected UEs"
ALL_UES_COND = [{"testCondInfo": {"testType": ("ul-rSRP", "true"), "testExpr": "lessthan",
                                  "testValue": ("valueInt", 1000)}}]


def _mean(v: Any) -> float:
    if isinstance(v, (list, tuple)):
        vals = [float(x) for x in v if x is not None]
        return sum(vals) / len(vals) if vals else 0.0
    return float(v) if v is not None else 0.0


def parse_ue_meas_data(meas: Mapping[str, Any], t: float) -> KpmReport:
    """KPM indication (as returned by e2sm_kpm.extract_meas_data) -> KpmReport."""
    ues = []
    for ue_id, data in meas.get("ueMeasData", {}).items():
        m = data.get("measData", {})
        ues.append(UeMeas(ue_id=int(ue_id), dl_thp_kbps=_mean(m.get(THP_DL, 0.0)),
                          dl_prb_used=_mean(m.get(PRB_USED_DL, 0.0))))
    return KpmReport(t=t, ues=tuple(sorted(ues, key=lambda u: u.ue_id)))


def _plmn(plmn: str) -> dict[str, str]:
    return {"mcc": plmn[:3], "mnc": plmn[3:]}


def ccc_policy_ratio(policies: Sequence[SlicePolicy], snssai: Mapping[str, tuple[int, int]],
                     plmn: str, nr_cell_id_hex: str) -> tuple[bytes, bytes]:
    """E2SM-CCC control header + message (JSON) setting O-RRMPolicyRatio per slice."""
    structs = []
    for p in policies:
        sst, sd = snssai[p.slice]
        ran_cfg = {
            "resourceType": "PRB_DL",
            "rRMPolicyMemberList": [{"plmnId": _plmn(plmn),
                                     "snssai": {"sst": sst, "sd": f"{sd:06X}"}}],
            "rRMPolicyMaxRatio": p.max_ratio,
            "rRMPolicyMinRatio": p.min_ratio,
            "rRMPolicyDedicatedRatio": p.dedicated_ratio,
        }
        structs.append({
            "ranConfigurationStructureName": "O-RRMPolicyRatio",
            "oldValuesOfAttributes": {"ranConfigurationStructure": ran_cfg},
            "newValuesOfAttributes": {"ranConfigurationStructure": ran_cfg},
        })
    hdr = {"controlHeaderFormat": {"ricStyleType": 2}}
    msg = {"controlMessageFormat": {"listOfCellsControlled": [{
        "cellGlobalId": {"plmnIdentity": _plmn(plmn), "nRCellIdentity": nr_cell_id_hex},
        "listOfConfigurationStructures": structs,
    }]}}
    return json.dumps(hdr).encode(), json.dumps(msg).encode()


def plmn_bcd_bytes(plmn: str) -> bytes:
    """PLMN '00101' -> 3-byte BCD PLMN Identity (TS 24.008 10.5.1.13 / TS 38.413).

    For 2-digit MNCs (our 00101) this equals oran-sc-ric lib/utils.py
    plmn_to_bytes(plmn_string_to_bcd(...)) -> 00f110. For 3-digit MNCs the upstream
    helper orders the MNC digits differently (310410 -> 134001 vs 130014 here).
    """
    mcc, mnc = plmn[:3], plmn[3:]
    if len(mnc) == 2:
        mnc = mnc + "f"
    digits = [mcc[1] + mcc[0], mnc[2] + mcc[2], mnc[1] + mnc[0]]
    return bytes(int(d, 16) for d in digits)


def rc_slice_quota_params(policy: SlicePolicy, sst: int, sd: int, plmn: str) -> dict[str, Any]:
    """E2SM-RC control message format 1 for style 2 / action 6 (Slice-level PRB quota).

    Same RAN parameter tree as oran-sc-ric e2sm_rc_module.send_control_request_style_2_action_6,
    with the slice (SST/SD) and PLMN as arguments instead of hard-coded values.
    """

    def elem(pid: int, value: tuple[str, Any]) -> dict[str, Any]:
        return {"ranParameter-ID": pid,
                "ranParameter-valueType": ("ranP-Choice-ElementFalse", {"ranParameter-value": value})}

    def struct(pid: int, items: list[dict[str, Any]]) -> dict[str, Any]:
        return {"ranParameter-ID": pid, "ranParameter-valueType": (
            "ranP-Choice-Structure", {"ranParameter-Structure": {"sequence-of-ranParameters": items}})}

    def lst(pid: int, items: list[dict[str, Any]]) -> dict[str, Any]:
        return {"ranParameter-ID": pid, "ranParameter-valueType": (
            "ranP-Choice-List", {"ranParameter-List": {"list-of-ranParameter": [
                {"sequence-of-ranParameters": items}]}})}

    member = struct(6, [
        elem(7, ("valueOctS", plmn_bcd_bytes(plmn))),
        struct(8, [elem(9, ("valueOctS", sst.to_bytes(1, "big"))),
                   elem(10, ("valueOctS", sd.to_bytes(3, "big")))]),
    ])
    group = struct(2, [
        struct(3, [lst(5, [member])]),  # RAN parameter ID 4 is skipped in the spec
        elem(11, ("valueInt", policy.min_ratio)),
        elem(12, ("valueInt", policy.max_ratio)),
        elem(13, ("valueInt", policy.dedicated_ratio)),
    ])
    return {"ric-controlMessage-formats": ("controlMessage-Format1", {"ranP-List": [lst(1, [group])]})}


def rc_per_ue_policies(policies: Sequence[SlicePolicy], ue_slice: Mapping[int, str]
                       ) -> list[tuple[int, SlicePolicy]]:
    """Map slice policies onto RC 2/6 messages, one per UE.

    In srsRAN release_25_10 an RC 2/6 request is applied to the *addressed UE*
    (du_ue_ric_configuration_procedure.cpp turns min/max ratio into that UE's
    PDSCH/PUSCH grant-size limits). To reserve a share for the priority slice
    we therefore cap the best-effort UEs: max = 100 - priority min.
    """
    by_slice = {p.slice: p for p in policies}
    pri_min = by_slice["priority"].min_ratio if "priority" in by_slice else 0
    out = []
    for ue_id, sl in sorted(ue_slice.items()):
        if sl == "best_effort":
            cap = max(1, 100 - pri_min)
            out.append((ue_id, SlicePolicy("best_effort", 0, cap, 0)))
        else:
            out.append((ue_id, SlicePolicy("priority", 0, 100, 0)))
    return out
