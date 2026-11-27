"""E2SM payload builders/parsers (pure; no RMR, no asn1tools)."""

from __future__ import annotations

import json

from xapp.adapters import e2msgs
from xapp.model import SlicePolicy

SNSSAI = {"priority": (1, 1), "best_effort": (1, 2)}


def test_parse_kpm_format3_example_from_upstream_docstring():
    # shape copied from oran-sc-ric e2sm_kpm_module._extract_content_ind_msg_f3 + extract_meas_data
    meas = {"ueMeasData": {
        0: {"measData": {"DRB.UEThpDl": [2500.0], "RRU.PrbUsedDl": [30]}},
        1: {"measData": {"DRB.UEThpDl": [1000.0, 3000.0], "RRU.PrbUsedDl": [20, 22]}},
    }}
    r = e2msgs.parse_ue_meas_data(meas, t=5.0)
    assert r.t == 5.0
    assert [(u.ue_id, u.dl_thp_kbps, u.dl_prb_used) for u in r.ues] == [(0, 2500.0, 30.0), (1, 2000.0, 21.0)]


def test_parse_kpm_tolerates_missing_metrics_and_empty():
    assert e2msgs.parse_ue_meas_data({}, 0).ues == ()
    r = e2msgs.parse_ue_meas_data({"ueMeasData": {"3": {"measData": {}}}}, 0)
    assert r.ues[0].ue_id == 3 and r.ues[0].dl_thp_kbps == 0.0


def test_ccc_message_one_structure_per_slice_with_sd():
    pols = [SlicePolicy("priority", 40, 100, 0), SlicePolicy("best_effort", 0, 100, 0)]
    hdr, msg = e2msgs.ccc_policy_ratio(pols, SNSSAI, "00101", "00066C000")
    assert json.loads(hdr) == {"controlHeaderFormat": {"ricStyleType": 2}}
    cell = json.loads(msg)["controlMessageFormat"]["listOfCellsControlled"][0]
    assert cell["cellGlobalId"] == {"plmnIdentity": {"mcc": "001", "mnc": "01"}, "nRCellIdentity": "00066C000"}
    structs = cell["listOfConfigurationStructures"]
    assert len(structs) == 2
    new = structs[0]["newValuesOfAttributes"]["ranConfigurationStructure"]
    assert new["rRMPolicyMinRatio"] == 40 and new["rRMPolicyMaxRatio"] == 100
    assert new["resourceType"] == "PRB_DL"
    assert new["rRMPolicyMemberList"][0]["snssai"] == {"sst": 1, "sd": "000001"}
    be = structs[1]["newValuesOfAttributes"]["ranConfigurationStructure"]
    assert be["rRMPolicyMemberList"][0]["snssai"]["sd"] == "000002"


def test_plmn_bcd_matches_upstream_for_2_digit_mnc():
    assert e2msgs.plmn_bcd_bytes("00101").hex() == "00f110"  # == oran-sc-ric utils (checked)
    assert e2msgs.plmn_bcd_bytes("99970").hex() == "99f907"
    assert e2msgs.plmn_bcd_bytes("310410").hex() == "130014"  # TS 24.008 order


def _ids(node, out):
    if isinstance(node, dict):
        if "ranParameter-ID" in node:
            out.append(node["ranParameter-ID"])
        for v in node.values():
            _ids(v, out)
    elif isinstance(node, (list, tuple)):
        for v in node:
            _ids(v, out)
    return out


def test_rc_style2_action6_parameter_tree():
    msg = e2msgs.rc_slice_quota_params(SlicePolicy("best_effort", 0, 60, 0), sst=1, sd=2, plmn="00101")
    assert sorted(_ids(msg, [])) == [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 13]  # ID 4 skipped (spec)
    flat = repr(msg)
    assert "b'\\x00\\x00\\x02'" in flat  # SD as 3 octets
    assert "('valueInt', 60)" in flat


def test_rc_maps_slice_policy_onto_best_effort_ue_cap():
    pols = [SlicePolicy("priority", 30, 100), SlicePolicy("best_effort", 0, 100)]
    per_ue = e2msgs.rc_per_ue_policies(pols, {0: "priority", 1: "best_effort"})
    assert per_ue[0] == (0, SlicePolicy("priority", 0, 100, 0))
    assert per_ue[1] == (1, SlicePolicy("best_effort", 0, 70, 0))
