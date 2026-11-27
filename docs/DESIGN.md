# Design

This document covers the architecture, each decision and why, the RAN concepts
in plain language, and what was verified in upstream source versus what still
needs a live run. Versions: see [../VERSIONS.md](../VERSIONS.md).

> **Status.** All code, configs and tests are written. Unit, xApp and replay tests
> pass in CI. The testbed itself (gNB + srsUE + Open5GS + RIC) has **not yet been
> run end-to-end**, because no Linux host was available during development.
> Everything marked *verified in source* was checked against the pinned upstream
> code. Everything marked *open item* must be confirmed on the first live run.

## 1. Concepts in plain language

**gNB.** The 5G base station. It runs the radio protocol stack and connects
phones (UEs) to the core network. Here it is srsRAN Project's `gnb` binary.

**CU / DU.** 5G splits the gNB into a Central Unit and a Distributed Unit. The
**DU** does the real-time work: MAC scheduler, RLC, PHY. It decides every
1 ms slot which UE gets which radio resources. The **CU** does the non-real-time
work: RRC signalling, PDCP and the connection to the core. They talk over F1.
srsRAN can run them as one process (what we do) or split. Slicing quotas act in
the **DU's MAC scheduler**, so our E2 agent is the DU agent (`enable_du_e2: true`).

**5G core: AMF, UPF.** The **AMF** (Access and Mobility Management Function)
handles signalling: registration, authentication, which slices a UE may use. The
gNB talks to it over NGAP (on SCTP) after an **NG Setup** handshake. The **UPF**
(User Plane Function) forwards user data between the gNB (GTP-U tunnel) and the
data network. We use Open5GS, all functions in one container.

**PDU session.** A UE's data connection through the core: it has an IP address
(e.g. 10.45.1.2), a DNN/APN (`srsapn`) and one slice. Without a PDU session the
UE is registered but cannot send IP traffic. srsUE prints
`PDU Session Establishment successful. IP: ...` when it has one.

**Network slice and S-NSSAI (SST/SD).** A slice is a logical network with its
own service guarantees on shared infrastructure. It is identified by an
**S-NSSAI**: **SST** (Slice/Service Type, 8 bits: 1 = eMBB, 2 = URLLC, ...) plus
an optional **SD** (Slice Differentiator, 24 bits) to tell slices of the same
type apart. Ours are SST 1/SD 1 (priority) and SST 1/SD 2 (best effort). The
same S-NSSAI must be configured consistently in four places: the subscriber
record, the AMF's supported list, the gNB (advertised + scheduler policy) and
the UE's requested NSSAI.

**PRB.** Physical Resource Block: 12 subcarriers × one slot, the unit the MAC
scheduler hands out. Our 10 MHz carrier at 15 kHz subcarrier spacing has **52 PRBs**.
A slice "PRB quota" is a share of these.

**Near-RT RIC.** The Near-Real-Time RAN Intelligent Controller. It is an O-RAN
platform that hosts **xApps** controlling the RAN on a 10 ms to 1 s timescale.
We run the O-RAN Software Community RIC (i-release) from srsRAN's `oran-sc-ric`
repo: e2term, e2mgr, submgr, rtmgr_sim, appmgr, dbaas, with RMR as the message bus.

**E2 interface / E2AP.** E2 connects the RIC to RAN nodes (here the gNB's DU).
**E2AP** is its application protocol (on SCTP, port 36421). It covers E2 Setup
(the node announces its RAN functions), RIC Subscription (an xApp asks for
reports), RIC Indication (the reports), and RIC Control (the xApp asks the node
to change something).

**E2SM-KPM.** An E2 Service Model for KPI monitoring: it defines how an xApp
subscribes to measurements (e.g. `DRB.UEThpDl`) and how they are encoded.
Report style 1 gives node-level values and style 4 gives per-UE values for all
UEs matching a condition. We use style 4.

**E2SM-RC.** The RAN Control service model. Control style 2 is "radio resource
allocation control", and **action 6 is "Slice-level PRB quota"**, which carries
an RRM policy: member slices (PLMN + S-NSSAI) plus min/max/dedicated PRB ratios.

**E2SM-CCC.** The Cell Configuration and Control service model. Its
`O-RRMPolicyRatio` structure carries the same RRM policy (min/max/dedicated
ratios per slice) as a cell configuration change.

**xApp.** An application on the Near-RT RIC. Ours subscribes to KPM, decides,
and sends control messages.

## 2. Architecture

```mermaid
flowchart LR
  subgraph host["one Linux host"]
    subgraph ns1["netns ue1"]
      UE1["srsUE #1<br/>priority slice<br/>SST1/SD1"]
      C1["iperf3 client"]
    end
    subgraph ns2["netns ue2"]
      UE2["srsUE #2<br/>best-effort slice<br/>SST1/SD2"]
      C2["iperf3 client"]
    end
    BR["ZMQ broker<br/>(GNU Radio, headless)"]
    GNB["srsRAN gNB<br/>CU+DU, E2 agent (DU)<br/>inter-slice scheduler"]
    S["iperf3 servers<br/>10.53.1.1"]
    subgraph core["docker: Open5GS"]
      AMF["AMF"] --- UPF["UPF"]
    end
    subgraph ric["docker: O-RAN SC Near-RT RIC"]
      E2T["e2term"] --- SUB["submgr"] --- E2M["e2mgr"]
      X["slicing xApp<br/>10.0.2.20"]
    end
  end
  UE1 <-- "ZMQ IQ" --> BR
  UE2 <-- "ZMQ IQ" --> BR
  BR <-- "ZMQ IQ<br/>2000/2001" --> GNB
  GNB -- "NGAP/SCTP" --> AMF
  GNB -- "GTP-U" --> UPF
  UPF --- S
  GNB <-- "E2AP/SCTP :36421" --> E2T
  E2T <-- "RMR" --> X
  X -. "KPM style 4: DRB.UEThpDl, RRU.PrbUsedDl" .-> X
```

Inside the xApp (`xapp/`):

```mermaid
flowchart LR
  E2["adapters/ric.py<br/>(oran-sc-ric xAppBase)"] -- "KpmReport (per UE)" --> L["loop.py"]
  L --> A["aggregate.py<br/>UE→slice sums"]
  A --> C["controller.py<br/>pure decide()"]
  C -- "Decision" --> L
  L -- "SlicePolicy" --> E2
  L --> D["decision_log<br/>decisions.jsonl, kpm_ticks.jsonl"]
  F["adapters/fake.py"] -. "tests / simulator" .-> L
```

The E2 adapter is the only code that knows about E2. The controller is a pure
function. The fake adapter lets the whole loop run in tests and against the
simulator.

## 3. Decisions and why

### Pinning and the archived srsRAN Project repo
`srsran/srsRAN_Project` `main` now contains only a README: development moved
to OCUDU in December 2025. We pin **`release_25_10`**, the last release with code,
and check out exact commits in `scripts/fetch_upstream.sh`. Upstream code is
fetched into `upstream/` and never committed. This keeps our code separate and
respects the AGPL-3.0 licenses.

### One gNB config for single- and multi-UE
`configs/gnb/gnb_zmq_slicing.yaml` is the oran-sc-ric example (E2 agent pointed
at 10.0.2.10) plus two slices and the multi-UE PRACH settings from the srsRAN
tutorial. The ZMQ broker sits on the same gNB ports (2000/2001), so one file
serves both profiles. Log/pcap paths are redirected per run with a second `-c`
overlay file, because srsRAN merges multiple `-c` files (its own compose file does this).

### Slices configured in four places
| Where | File | Key |
|---|---|---|
| Subscriber (UDM/UDR via MongoDB) | `configs/core/subscribers.csv` + `add_users_sliced.py` | `slice: [{sst, sd: "000001"}]` (format from open5gs-dbctl `add_ue_with_slice`) |
| AMF + NSSF | `configs/core/open5gs-5gc.yml` | `amf.plmn_support.s_nssai`, `nssf...nsi` (sd as 6 hex digits) |
| gNB | `configs/gnb/gnb_zmq_slicing.yaml` | `cu_cp.amf.supported_tracking_areas[].plmn_list[].tai_slice_support_list`, `cell_cfg.slicing[]` |
| UE | `configs/ue/*.conf` | `[slicing] nssai-sst`, `nssai-sd` (srsue `main.cc:147-148`) |

Upstream `add_users.py` hard-codes `{"sst": 1}` for every subscriber, so we
mount our own version over it rather than editing upstream files.

### Headless ZMQ broker instead of the GNU Radio GUI
The tutorial's `multi_ue_scenario.grc` needs a GUI and a click on "play".
`broker/zmq_broker.py` builds the same block graph in Python. I checked it by
parsing the `.grc`: REQ/REP ZMQ blocks, throttle at `samp_rate/slow_down`,
per-UE path-loss gains and an adder. So the testbed can start and stop it
unattended. Path loss defaults to 0 dB for both UEs (the GUI default is 0/10/20 dB),
so throughput differences between slices come from the scheduler, not the channel.

### KPM: per-UE metrics, slice sums in the xApp
*Verified in source* (`e2sm_kpm_du_meas_provider_impl.cpp`): **every KPM metric
is registered with `NO_LABEL`**, so the gNB cannot report per-slice values. We
subscribe with **report style 4** (all UEs matching a condition; we reuse the
always-true `ul-rSRP < 1000` condition from `kpm_mon_xapp.py`). The xApp sums
UE values per slice using a configured `ue_slice` map (gNB-CU-UE-F1AP-ID →
slice). In this testbed each UE belongs to exactly one slice.

### Actuator: E2SM-CCC by default, E2SM-RC 2/6 available
The project brief asks for E2SM-RC control style 2, action 6. Reading the gNB
source changed the plan:

* **Action ID.** The oran-sc-ric README says "only Action ID 2 from RIC Control
  Style 2 ... is supported" in one place and "Control Style 2, Action ID 6" in
  another. The code settles it: `simple_rc_xapp.py` → `e2sm_rc_module.py` sends
  `style_type=2, control_action_id=6`, and the gNB registers
  `e2sm_rc_control_action_2_6_du_executor` with action ID **6** ("Slice-level PRB quota").
* **What it does in srsRAN release_25_10.** The RC 2/6 control header names
  **one UE** (`gNB-DU-UEID` / `gNB-CU-UE-F1AP-ID`; the request fails if the UE is
  unknown). `du_ue_ric_configuration_procedure.cpp` turns the **first** policy
  group's min/max ratios into that **UE's PDSCH/PUSCH grant-size limits**
  (`// TODO remove when RRM group support is added to scheduler`). It does not
  change the cell's slice RRM policy.
* **E2SM-CCC `O-RRMPolicyRatio`** goes through `handle_operator_config_request`
  → `du_cell_manager.cpp`. That code finds the slice by PLMN+S-NSSAI and updates
  the **cell-level slice min/max RBs** used by the inter-slice scheduler. This is
  the actual slice-level quota.

So `e2.actuator: ccc` (the default) sends one O-RRMPolicyRatio structure per
slice. `e2.actuator: rc` sends RC 2/6 per UE and maps the slice policy onto a
**cap on the best-effort UEs** (max = 100 − priority min), which is how a
per-UE grant limit can reserve room for the other slice. Both encoders are in
`xapp/adapters/e2msgs.py` and unit-tested.

### Why `xAppBase` forces our container to 10.0.2.20
`xAppBase.__init__` hard-codes `xAPP_IP = "10.0.2.20"`, and the static routing
table `routes.rtg` sends RIC_INDICATION to `10.0.2.20:4560-4562` and
RIC_CONTROL_ACK to `10.0.2.20:4560`. Our compose override therefore gives
`slicing_xapp` that IP and moves the upstream `python_xapp_runner` to a separate
compose profile. Only one of the two can run at a time.

### License
All four upstream projects are AGPL-3.0. The real E2 adapter imports the
oran-sc-ric xApp library, so the xApp is a derivative work. The whole repo is
therefore AGPL-3.0, which also keeps the derived config files simple.

### Testbed automation
* **Order:** core → RIC → gNB (wait for NG Setup and E2 Setup) → UEs → broker
  (multi-UE only: the tutorial says gNB and *all* UEs must run before the
  broker starts) → routes → xApp.
* **Readiness** comes from log lines whose exact text was taken from upstream
  source (`testbed/logpatterns.py` cites file:line for each), and from Docker health.
* **sudo:** the CLI only ever calls `sudo -n`. Without passwordless sudo it prints
  the exact root commands and exits (code 2). For unattended runs, add a narrow
  sudoers rule yourself, e.g. in `/etc/sudoers.d/oran-testbed`:
  `you ALL=(root) NOPASSWD: /usr/sbin/ip, /path/to/gnb, /path/to/srsue, /usr/bin/kill`.
* **E2 60 s quirk:** `down` records when the gNB (E2 agent) stopped. `up` waits
  out the rest of the 60 s window, unless the RIC was recreated since then, in
  which case it has no memory of the old association (`testbed/e2guard.py`).
* **xApp quirk:** if no RIC indications appear within `indication_timeout_s`, the
  xApp is restarted, up to `max_restarts` times.
* **Run folder:** `runs/<timestamp>-<profile>/` with every log, copies of every
  config, `versions.txt` and `events.jsonl` (a timeline of what happened).

### The controller
`xapp/controller.py` holds the full rules. The design points:

* **It controls the priority slice's min ratio only.** Best effort stays at
  min 0 / max 100.
* **How srsRAN uses a min ratio** (*verified in source*,
  `inter_slice_scheduler.cpp`). A slice below its min RBs in a slot gets a
  high-priority candidate up to minRB. The rest is shared by slice priority, then
  delay, then round robin. So min is a guarantee **on top of** a fair share, not
  a partition, and unused reserved RBs are not wasted. Two consequences:
  1. raising min by D points only adds ~D/2 to the share while both slices are
     busy, so a raise is sized as `2 × the missing share` (`raise_gain`);
  2. **an idle reservation costs best effort nothing**, so the controller keeps
     it (`release_unused: false`). It only releases when priority is above
     target, which is the one case where the reservation takes PRBs from best effort.
* **Raise only if starved:** priority must be using its whole reservation.
  Otherwise it is demand-limited and more PRBs would not help.
* **Anti-oscillation:** a dead band between the miss threshold (−10%) and the
  release threshold (+15%); a predictive release check (would the slice still
  meet target after losing `step_down` points?); step limits; and a cooldown.
* **Loop timing.** KPM reports every **1000 ms** (`report_period_ms`, in the
  subscription). A decision uses a 3-report window. A policy takes effect about
  one report later. So the **cooldown must be ≥ window + actuation delay**: 5 s.
  With a 3 s cooldown the simulator showed the controller releasing four times in
  a row on stale samples (see TROUBLESHOOTING). The real period is measured by the
  xApp (`[xapp] KPM period: mean=...` on exit) and goes here after the first run:
  **measured KPM period: _placeholder, not yet measured_**.

### Simulator
`sim/` is a slice-level stand-in for the testbed, used for controller
development and for CI replay tests. It is **not** a model of srsRAN internals.
Per KPM period it does the following:

1. converts offered load to PRB demand;
2. gives each slice min(min PRBs, demand);
3. water-fills the rest, capped at max;
4. applies channel noise and a queue;
5. applies policies one period late.

Step 3 mirrors the srsRAN behaviour above. Units are fractions of capacity, so
its results are never presented as Mb/s.

## 4. KPM metrics this gNB supports

*Verified in source:* `lib/e2/e2sm/e2sm_kpm/e2sm_kpm_du_meas_provider_impl.cpp` and
`e2sm_kpm_cu_meas_provider_impl.cpp`, srsRAN_Project `release_25_10`. All are
`NO_LABEL`. The DU agent is the one enabled in our config.

| Metric | Levels | Unit / meaning (from the code) |
|---|---|---|
| `DRB.UEThpDl` / `DRB.UEThpUl` | node, UE | kbit/s (real), from RLC TX bytes over the metrics period |
| `RRU.PrbUsedDl` / `RRU.PrbUsedUl` | node, UE | mean PRBs per DL/UL slot (integer) |
| `RRU.PrbAvailDl` / `RRU.PrbAvailUl` | node, UE | available PRBs |
| `RRU.PrbTotDl` / `RRU.PrbTotUl` | node, UE | PRB usage percentage |
| `DRB.RlcSduDelayDl` | all | RLC SDU latency DL |
| `DRB.RlcDelayUl` | all | RLC SDU latency UL |
| `DRB.AirIfDelayUl` | all | UL air-interface delay |
| `DRB.RlcPacketDropRateDl` | all | RLC drop rate DL |
| `DRB.RlcSduTransmittedVolumeDL` / `...UL` | all | RLC SDU volume |
| `RACH.PreambleDedCell` | node | PRACH preamble count |
| `CQI`, `RSRP`, `RSRQ` | registered with UNKNOWN_LEVEL | not usable in reports |
| `DRB.PdcpReordDelayUl`, `DRB.PacketSuccessRateUlgNBUu` | node (CU-UP agent) | CU-UP agent is disabled in our config |

**Open item:** which of these actually carry non-zero values on this ZMQ setup
must be confirmed with `kpm_mon_xapp.py --kpm_report_style=4` on the first live
run. Record the result here.

## 5. Open items for the first live run

1. Run `testbed up` with `configs/testbed/single_ue.yaml`. Confirm each log
   pattern matches, fix any that don't, and log the fix in TROUBLESHOOTING.
2. Confirm KPM metric values (section 4) and the **real KPM reporting period**.
3. Confirm the **gNB-CU-UE-F1AP-IDs** of ue1/ue2 (kpm_mon style 4 prints `UE_id`) and set `ue_slice`.
4. Confirm the CCC control is accepted. The gNB logs
   `E2SM-CCC: O-RRMPolicyRatio Control Request` and the slice's RB limits change
   (`du_cell_manager`). If the gNB rejects `sd` in CCC, set `e2.actuator: rc`.
5. Run `experiments/calibrate.py`, then `run_testbed.py --reps 3`, and put the
   table and plots in the README.
6. Fill in the host table in VERSIONS.md.
