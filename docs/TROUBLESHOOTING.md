# Troubleshooting log

Every problem hit while building this project: symptom, cause, fix. Entries
from the live testbed get added after the first real run.

## Setup / upstream

### srsRAN_Project clone has no source code
* **Symptom:** after `git clone github.com/srsran/srsRAN_Project`, the tree contains only `README.md`.
* **Cause:** the repo was archived. Development moved to OCUDU (gitlab.com/ocudu/ocudu)
  in December 2025, and the final commit on `main` (`6ee24f9`) removed the code.
* **Fix:** pin tag `release_25_10` (`d2f4b70`). `scripts/fetch_upstream.sh` does this and
  checks the commit hash.

### Development host cannot run the testbed
* **Symptom:** `wsl --status`: "WSL2 is unable to start since virtualization is not enabled".
* **Cause:** Windows 11 laptop with virtualization off in firmware. The testbed needs a
  Linux kernel with SCTP (NGAP, E2AP) and network namespaces (one per UE).
* **Fix (pending):** run on native Ubuntu 22.04 or a Linux VM. Until then, the code is
  developed against unit tests, a fake E2 adapter and the slice-level simulator.

## Reading upstream

### oran-sc-ric README contradicts itself on the RC action ID
* **Symptom:** "only Action ID 2 from RIC Control Style 2 (i.e., Slice-level PRB Quota
  control) is supported" vs "Control Style 2, Action ID 6" a few lines later.
* **Cause:** a stale sentence in the README.
* **Fix:** read the code. `e2sm_rc_module.py` sends `control_action_id=6`. The gNB registers
  `e2sm_rc_control_action_2_6_du_executor(..., 6)` named "Slice-level PRB quota". **6** is correct.

### RC "slice-level PRB quota" is actually per UE in this gNB release
* **Symptom (from reading code):** the RC 2/6 header must name a UE. The quota becomes that
  UE's PDSCH/PUSCH grant-size limits, not the slice's RRM policy.
* **Cause:** `du_ue_ric_configuration_procedure.cpp` uses only `rrm_policy_ratio_list[0]` and
  sets `res_alloc_cfg.pdsch_grant_size_limits`, with
  `// TODO remove when RRM group support is added to scheduler`.
* **Fix:** use E2SM-CCC `O-RRMPolicyRatio`, which updates the cell-level slice RBs via
  `du_cell_manager.cpp`. RC 2/6 is kept as `e2.actuator: rc`, mapped to a cap on best-effort UEs.

### oran-sc-ric CCC/RC helpers hard-code the slice
* **Symptom:** `e2sm_ccc_module.py` sends `sst: 1` with `sd` commented out.
  `e2sm_rc_module.py` hard-codes PLMN 00101, SST 1, SD 1.
* **Cause:** example code.
* **Fix:** build the payloads ourselves (`xapp/adapters/e2msgs.py`) with SST/SD per slice.
  The gNB parses CCC `sd` as a 6-hex-digit string (`fixed_octstring<3>` `from_string`,
  `lib/asn1/e2sm/e2sm_ccc.cpp`).

### KPM has no per-slice metrics
* **Symptom:** no way to request "throughput of slice X".
* **Cause:** every metric in `e2sm_kpm_du_meas_provider_impl.cpp` is registered `NO_LABEL`.
* **Fix:** KPM report style 4 (per UE), then sum per slice in the xApp from a UE → slice map.

### Upstream PLMN helper differs for 3-digit MNCs
* **Symptom:** oran-sc-ric `plmn_to_bytes(plmn_string_to_bcd("310410"))` gives `134001`;
  TS 24.008 BCD is `130014`.
* **Cause:** MNC digit order in the upstream helper.
* **Fix:** none needed for PLMN 00101 (both give `00f110`). Our encoder follows TS 24.008 and
  is unit-tested.

### xApp container must own 10.0.2.20
* **Symptom (from reading code):** a second xApp container with another IP would get no
  indications or control ACKs.
* **Cause:** `xAppBase` hard-codes `xAPP_IP = "10.0.2.20"`, and the static `routes.rtg`
  routes 12050/12041/12042 to `10.0.2.20`.
* **Fix:** our `slicing_xapp` uses 10.0.2.20. The upstream `python_xapp_runner` moves to compose
  profile `examples`, so only one of them runs.

### xApp base image is Python 3.8
* **Symptom:** `python_xapp_runner` is `FROM python:3.8-slim`, while the project targets 3.10+.
* **Fix:** the `xapp` package avoids 3.9+/3.10+ runtime features (`from __future__ import
  annotations`, no `zip(strict=)`, no `match`). CI runs the xApp tests in a `python:3.8-slim` container.

### xApp crashed on import under Python 3.8 (caught by CI)
* **Symptom:** first CI run, `xapp-py38` job: `TypeError: 'ABCMeta' object is not subscriptable`
  at `xapp/adapters/base.py`, line 10.
* **Cause:** `ReportCallback = Callable[[KpmReport], None]` with `collections.abc.Callable` is a
  *runtime* expression, and `collections.abc` generics are only subscriptable from Python 3.9.
  `from __future__ import annotations` only defers annotations, not module-level aliases.
  Tests passed locally on 3.13, so only the 3.8 CI job caught it. The xApp container would have
  failed at start-up.
* **Fix:** use `typing.Callable` for that alias (with a `noqa: UP035` explaining why).

## Controller (found with the simulator)

### Raise steps too small: target reached after ~60 s
* **Symptom:** priority stepped on at t=40. The controller raised min 0→10→12→14 over 60 s and
  still missed the target.
* **Cause:** the step was proportional to the relative shortfall (≈10%), so 1–2 points per
  action. Since min sits on top of a fair share, +2 points of min only gives ~+1 point of share.
* **Fix:** size the raise as `raise_gain (2) × missing share`, capped at `step_up` (20).

### Raise after the traffic had already stopped
* **Symptom:** a raise at t=103, 3 s after priority traffic stopped.
* **Cause:** the 3-sample mean still contained samples from before the stop.
* **Fix:** a raise requires the *latest* sample to show demand too.

### Releasing four times in a row on stale data
* **Symptom:** after reaching the target, the controller released 40→35→30→25→20 in quick
  succession, fell below target, then raised again (a slow oscillation).
* **Cause:** cooldown (3 s) = window (3 reports), but a policy takes effect ~1 report after it
  is sent. Every decision still averaged one pre-release sample.
* **Fix:** cooldown 5 s (≥ window + actuation delay). The release must also predict that the
  slice stays above `target × (1 + aim_margin)`.

### Releasing an idle reservation made bursty traffic worse
* **Symptom:** bursty scenario: 25% priority miss rate with the xApp vs 3% with a fixed 30% split
  (5 seeds). The controller reset min to 0 between bursts and re-raised it at every burst.
* **Cause:** in srsRAN a min ratio is not dedicated. An idle reservation costs best effort
  nothing (unused RBs are shared), so releasing it gains nothing and costs a reaction delay.
* **Fix:** `release_unused: false` by default. Release only when priority is above target. Bursty
  miss rate dropped to 4.3% with 4 actions per run instead of 18.6.

## Live testbed

_No entries yet: the testbed has not been run on a Linux host. Add each problem here as
symptom / cause / fix._
