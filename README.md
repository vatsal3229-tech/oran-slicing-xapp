# oran-slicing-xapp

[![ci](https://github.com/vatsal3229-tech/oran-slicing-xapp/actions/workflows/ci.yml/badge.svg)](https://github.com/vatsal3229-tech/oran-slicing-xapp/actions/workflows/ci.yml)

A closed-loop **RAN slicing xApp** for the O-RAN SC Near-RT RIC, plus the
automation for a 5G standalone testbed that runs entirely in software on one Linux
host:

* srsRAN Project gNB, Open5GS core, srsUE over a ZMQ virtual radio;
* two network slices (priority / best effort), one UE each;
* the xApp reads per-UE throughput and PRB usage over **E2SM-KPM**, works out
  per-slice demand, and adjusts the priority slice's **PRB quota** over E2.

> **Status: honest summary**
> * Testbed automation, configs, xApp, controller, simulator, experiments and docs are written.
>   56 tests pass in CI.
> * The testbed has **not been run end-to-end yet**: development happened on a Windows laptop
>   without virtualization. So there are **no measured testbed numbers** in this README, only
>   placeholders. The results below come from a **slice-level simulator** and are labelled as such.
> * Every config key, metric name and log pattern was checked against the pinned upstream
>   source ([VERSIONS.md](VERSIONS.md)). Items that need a live run are listed in
>   [docs/DESIGN.md §5](docs/DESIGN.md#5-open-items-for-the-first-live-run).

## Architecture

```mermaid
flowchart LR
  subgraph host["one Linux host"]
    UE1["srsUE 1 (netns ue1)<br/>priority slice SST1/SD1"]
    UE2["srsUE 2 (netns ue2)<br/>best effort SST1/SD2"]
    BR["ZMQ broker<br/>(GNU Radio, headless)"]
    GNB["srsRAN gNB<br/>E2 agent (DU)"]
    CORE["Open5GS 5GC<br/>(docker)"]
    subgraph ric["O-RAN SC Near-RT RIC (docker)"]
      E2T["e2term / submgr / e2mgr"]
      X["slicing xApp"]
    end
    IP["iperf3 servers"]
  end
  UE1 <--> BR
  UE2 <--> BR
  BR <-- "ZMQ IQ samples" --> GNB
  GNB -- "NGAP + GTP-U" --> CORE --- IP
  GNB <-- "E2AP (SCTP 36421)" --> E2T <-- "RMR" --> X
  X -- "KPM style 4 subscription" --> E2T
  X -- "slice PRB policy (E2SM-CCC / E2SM-RC 2-6)" --> E2T
```

The xApp is split into an **E2 adapter** (the only code that speaks E2), a
**pure controller function** (metrics history → decision; no I/O), and a
**decision log** (each action with the metrics that triggered it). A fake E2
adapter runs the whole xApp in tests and against the simulator. The full design,
with every decision explained and the RAN concepts in plain language, is in
**[docs/DESIGN.md](docs/DESIGN.md)**.

Things I found by reading the srsRAN and oran-sc-ric source (details in DESIGN.md):

* srsRAN's KPM metrics carry **no slice label**, so per-slice values are summed in the xApp from per-UE reports.
* In this gNB release, **E2SM-RC style 2 / action 6** (the action ID is 6; the oran-sc-ric
  README contradicts itself) sets **one UE's grant-size limits**. The cell's slice quota is
  changed through **E2SM-CCC `O-RRMPolicyRatio`**, which is the xApp's default actuator. RC 2/6
  is available as an option.
* A slice **min ratio is a priority guarantee, not a partition**: unused reserved PRBs go to
  other slices. This shaped the controller ([scheduler notes](docs/srsran_scheduler_notes.md)).

## Repository layout

```
testbed/            Python CLI: up | check | down | logs | status (order, readiness, run folders)
configs/            gNB / UE / Open5GS configs (each derived from a cited upstream file) + testbed profiles
broker/             headless multi-UE ZMQ broker (same graph as the srsRAN tutorial's .grc)
xapp/               slicing xApp: adapters/ (E2), aggregate, controller, loop, decision_log, Dockerfile
sim/                slice-level cell simulator (stand-in for the testbed; CI replay tests)
experiments/        scenarios/*.yaml, calibrate, run_testbed, run_sim, report
results/sim/        simulator results (table + plots + raw JSONL)
docs/               DESIGN.md, TROUBLESHOOTING.md, srsran_scheduler_notes.md
scripts/            fetch_upstream.sh, install_deps.sh, build_upstream.sh
upstream/           (not committed) srsRAN_Project, srsRAN_4G, oran-sc-ric at pinned commits
```

## Setup (Ubuntu 22.04, native or VM)

```bash
git clone https://github.com/vatsal3229-tech/oran-slicing-xapp && cd oran-slicing-xapp
./scripts/fetch_upstream.sh            # pinned upstream commits -> upstream/
sudo ./scripts/install_deps.sh         # build deps, libzmq, gnuradio, iperf3 (you run this)
# install Docker Engine + compose plugin (docs.docker.com), add yourself to the docker group
./scripts/build_upstream.sh            # gNB + srsUE with ZeroMQ (no sudo)
python3 -m venv .venv && . .venv/bin/activate && pip install -e ".[dev]"
```

The gNB, srsUE and `ip netns` need root. The CLI only calls `sudo -n`. If
passwordless sudo is not set up, it prints the exact commands to run yourself
(see DESIGN.md, "sudo").

## Running

```bash
# Phase 1: one UE, example KPM monitor xApp
python -m testbed --profile configs/testbed/single_ue.yaml up      # starts everything, then runs checks
python -m testbed --profile configs/testbed/single_ue.yaml check   # core / NG setup / E2 setup / PDU session / ping / KPM
python -m testbed logs gnb -n 50
python -m testbed down

# Phases 2-3: two slices, slicing xApp
python -m testbed --profile configs/testbed/two_slices.yaml up
python -m experiments.calibrate                  # measures this host's max DL cell throughput
python -m experiments.run_testbed --reps 3       # every scenario: fixed split vs xApp
python -m experiments.report --root results/testbed
```

Scenario rates are **fractions of the calibrated cell capacity**, because ZMQ
throughput depends on the host CPU. Each run writes `runs/<timestamp>/` with
every log, the exact configs used, versions and an event timeline.

## Results

### Live testbed

_Placeholder: not yet run. After `run_testbed.py`, this section gets the table
from `results/testbed/summary.md` and the plots from `results/testbed/plots/`._

| Item | Value |
|---|---|
| Calibrated max DL cell throughput | _placeholder_ |
| Measured KPM reporting period | _placeholder_ |

### Simulator (not the testbed)

The same xApp code (loop, controller, decision log) runs against `sim/`, a
slice-level model of srsRAN's min/max slice semantics with channel noise and one
report of actuation delay. Throughput is a fraction of cell capacity. Priority
target = 0.6 × capacity. Fixed split = priority min ratio 30%. 5 seeds per row.
Produced by `python -m experiments.run_sim` ([results/sim/summary.md](results/sim/summary.md)).

| Scenario | Mode | Priority target miss rate | Best-effort thp | Control actions | Reaction time (s) |
|---|---|---|---|---|---|
| both_full_load | fixed split | 1.7% ± 1.2% | 0.38 ± 0.01 | 0 | 1.00 ± 0.00 |
| both_full_load | xApp | 5.4% ± 2.4% | 0.40 ± 0.02 | 4.8 ± 0.8 | 3.80 ± 2.28 |
| bursty_priority | fixed split | 3.0% ± 2.5% | 0.76 ± 0.01 | 0 | 1.10 ± 0.15 |
| bursty_priority | xApp | 4.3% ± 3.0% | 0.76 ± 0.01 | 4.0 ± 0.7 | 1.43 ± 0.30 |
| priority_step | fixed split | 2.0% ± 3.0% | 0.72 ± 0.02 | 0 | 1.00 ± 0.00 |
| priority_step | xApp | 10.0% ± 1.7% | 0.73 ± 0.02 | 4.0 ± 2.2 | 4.20 ± 1.79 |
| priority_channel_drop | fixed split | 62.3% ± 0.6% | 0.38 ± 0.01 | 0 | 1.00 ± 0.00 |
| priority_channel_drop | xApp | 12.4% ± 1.4% | 0.26 ± 0.01 | 6.4 ± 1.7 | 3.80 ± 2.28 |
| best_effort_only | both | n/a | 1.00 ± 0.02 | 0 | n/a |

How to read it:
* **A well-chosen fixed split is hard to beat while conditions stay the way it was tuned for.**
  The min ratio is not dedicated, so a static reservation costs best effort nothing when
  priority is idle (`best_effort_only`: 1.00 in both modes). The xApp starts with no
  reservation and pays a few seconds of reaction time to learn it.
* **The xApp earns its keep when conditions change.** In `priority_channel_drop` the priority
  UE's per-PRB rate falls by 30% at t=60 s. The fixed split then misses its target 62% of the
  time, while the xApp raises the reservation and misses 12%. It does this at best effort's
  expense, which is the intended trade-off.
* An earlier controller version released idle reservations and had a **25% miss rate** on bursty
  traffic. The table above shows the version after that was fixed. TROUBLESHOOTING.md has the
  history.

![priority_channel_drop](results/sim/plots/priority_channel_drop.png)
![bursty_priority](results/sim/plots/bursty_priority.png)

## Tests and CI

`pytest` covers:
* the **controller**: synthetic traces, including dead band, cooldown, step limits,
  demand-limited vs starved, idle, and a noisy plant that must not oscillate;
* the **whole xApp** with the fake E2 adapter, including send failures and unmapped UEs;
* the **E2 payload builders** (CCC JSON, RC 2/6 parameter tree, KPM parsing, PLMN BCD);
* the **testbed orchestrator** with a fake runner and clock (order, sudo handling, E2 60 s
  guard, xApp restart quirk, checks, teardown);
* **controller replay** against the simulator for every scenario.

GitHub Actions runs:
* lint and all tests on Python 3.10 and 3.12;
* the xApp tests on **Python 3.8** (the RIC's `python_xapp_runner` base image);
* compose file validation.

**The full testbed does not run in CI.** It needs SCTP, network namespaces, root
and several minutes of start-up.

## Known limitations

* **ZMQ throughput** is limited and host-dependent, hence calibration and relative targets.
  The broker's `slow_down` throttle (tutorial default 4) also scales it.
* **About 1 s control loop.** KPM reports every 1000 ms. Decisions use a 3-report window and a
  5 s cooldown, so reaction is several seconds. That is fine for slice SLA management, but not
  for per-slot scheduling (that is the DU's job).
* **Single host, single cell, two UEs.** No real RF, no mobility (srsUE has no handover).
* **UE → slice mapping is configured**, keyed by gNB-CU-UE-F1AP-ID, because KPM has no slice
  label. It must be confirmed on the first run.
* **RC 2/6 in this gNB release is per UE** (grant-size limits). The xApp uses E2SM-CCC for real
  slice quotas by default.
* **The simulator is not srsRAN.** It models only the slice-level min/max behaviour, which is
  enough to develop and regression-test the controller. It is not evidence of testbed performance.
* srsRAN Project is archived (moved to OCUDU) and srsUE's 5G support is no longer developed.
  This project pins the last releases.

## Licenses

This repository is licensed under **AGPL-3.0-or-later** ([LICENSE](LICENSE)). The
upstream projects it builds on are all AGPL-3.0 and are **not** included. They are
fetched into `upstream/` at pinned commits:

* [srsRAN Project](https://github.com/srsran/srsRAN_Project) (gNB): AGPL-3.0
* [srsRAN 4G](https://github.com/srsran/srsRAN_4G) (srsUE): AGPL-3.0
* [oran-sc-ric](https://github.com/srsran/oran-sc-ric) (RIC compose, example xApps, xApp
  library): AGPL-3.0. The slicing xApp image copies its `xApps/python/lib` and imports
  `xAppBase`, which is why this repo is AGPL.
* [Open5GS](https://github.com/open5gs/open5gs): AGPL-3.0, built inside the container from
  srsRAN's Dockerfile.

Files derived from upstream (`configs/core/add_users_sliced.py`,
`configs/core/open5gs-5gc.yml`, the gNB/UE configs and `broker/zmq_broker.py`)
name their source at the top.

## How I used AI coding tools

I built this project with Claude Code as a pair programmer. I set the rules up
front: read the upstream repos instead of working from memory, never invent a
number, and log every problem. Claude cloned and read the srsRAN, oran-sc-ric and
Open5GS source to check config keys, metric names, log strings and the RC/CCC
control paths. It also wrote most of the first-draft code, tests and docs. I
reviewed the design decisions, and the controller was iterated against the
simulator (each iteration is in TROUBLESHOOTING.md). The live testbed runs, and
any fixes they need, are still to do on a Linux host.
