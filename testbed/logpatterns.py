"""Readiness/health patterns, taken from the upstream source (not from memory).

Each pattern cites the line that prints it. If a future upstream release changes
a message, the matching unit test (tests/test_logpatterns.py) documents what we
expected, and docs/TROUBLESHOOTING.md says where to look.

All patterns are verified against source only. They still need to be confirmed
against real logs on the first testbed run (see docs/DESIGN.md, "Open items").
"""

from __future__ import annotations

import re

# --- gNB (srsRAN_Project release_25_10) -----------------------------------------

# lib/ngap/gateways/n2_connection_client_factory.cpp:266 prints
#   "{if_name}: Connection to {dest_name} on {addr}:{port} completed"
# with if_name="N2", dest_name="AMF" (same file, lines 299-300). SCTP is up.
GNB_N2_CONNECTED = re.compile(r"N2: Connection to AMF on [\d.]+:\d+ completed")

# lib/cu_cp/routines/amf_connection_setup_routine.cpp:73
#   logger.info("Connected to AMF. Supported PLMNs: {}", ...)
# logged after a successful NG Setup Response. This is our "NG setup OK".
GNB_NG_SETUP_OK = re.compile(r"Connected to AMF\. Supported PLMNs:")
# same file, line 76
GNB_NG_SETUP_FAIL = re.compile(r"Failed to connect to AMF")

# lib/e2/procedures/e2_setup_procedure.cpp:119 / :122 / :57
E2_SETUP_OK = re.compile(r"E2 Setup procedure successful\.")
E2_SETUP_FAIL = re.compile(r"E2 Setup procedure failed\.")
E2_TIME_TO_WAIT = re.compile(r"Received E2SetupFailure with Time to Wait IE")

# lib/e2/e2sm/e2sm_rc/e2sm_rc_control_action_du_executor.cpp (RC style 2 / action 6)
RC_SLICE_QUOTA_RX = re.compile(r"Slice-level PRB quota Control Request for UE")
# lib/e2/e2sm/e2sm_ccc/e2sm_ccc_control_action_du_executor.cpp:159
CCC_POLICY_RX = re.compile(r"E2SM-CCC: O-RRMPolicyRatio Control Request")

# --- srsUE (srsRAN_4G cc8f48a) --------------------------------------------------

# srsue/src/stack/rrc_nr/rrc_nr.cc:2190
UE_RRC_CONNECTED = re.compile(r"RRC Connected")
# srsue/src/stack/upper/nas_5g.cc:1328
UE_PDU_SESSION = re.compile(r"PDU Session Establishment successful\. IP: (\d+\.\d+\.\d+\.\d+)")
# srsue/src/stack/upper/nas_5g_procedures.cc:73
UE_PDU_REJECT = re.compile(r"PDU Session Establishment Reject with cause: (.*)")
# srsue/src/stack/rrc_nr/rrc_nr.cc:266 / :2269
UE_RRC_REJECT = re.compile(r"Received RRC Reject")
UE_RRC_RELEASE = re.compile(r"Received RRC Release")

# --- example xApps (oran-sc-ric 621ade2) ----------------------------------------

# xApps/python/kpm_mon_xapp.py my_subscription_callback()
XAPP_INDICATION = re.compile(r"RIC Indication Received from (\S+) for Subscription ID: (\d+)")
# our own xApp (xapp/main.py) prints this on each KPM report it processes
SLICING_XAPP_REPORT = re.compile(r"\[kpm\] report t=")


def found(pattern: re.Pattern[str], text: str) -> bool:
    return pattern.search(text) is not None


def ue_ip(text: str) -> str | None:
    """IP from the last 'PDU Session Establishment successful' line, if any."""
    matches = UE_PDU_SESSION.findall(text)
    return matches[-1] if matches else None


def count(pattern: re.Pattern[str], text: str) -> int:
    return sum(1 for _ in pattern.finditer(text))
