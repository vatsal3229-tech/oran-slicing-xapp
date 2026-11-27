# How a slice quota from the RIC changes PRB allocation in srsRAN

Read from srsRAN_Project `release_25_10` (`d2f4b70`). The file paths are under
`upstream/srsRAN_Project/`. This is the Phase 4 note: reading only, no measurements.

## 1. The path of a quota, from E2 to the scheduler

### E2SM-CCC `O-RRMPolicyRatio` (our default actuator)

1. `lib/e2/e2sm/e2sm_ccc/e2sm_ccc_control_action_du_executor.cpp`
   * parses the JSON control message;
   * builds one `rrm_policy_ratio_group` per configuration structure, with members
     (PLMN, SST, optional SD) and min/max/dedicated ratios;
   * uses only `newValuesOfAttributes`;
   * calls `du_param_configurator.handle_operator_config_request(...)`.
2. `lib/du/du_high/du_manager/du_cell_manager.cpp` (`du_cell_manager::handle_cell_reconf_request`)
   * finds the cell's `rrm_policy_members` entry that matches each member;
   * converts the ratios to RBs: `min_prb = min_ratio/100 × nof_prbs` (truncated);
   * rejects `min > max`;
   * stores the new `rbs = {min, max}` and emits a `du_cell_slice_reconfig_request`
     for each policy that changed.
   The request must carry the cell's NR CGI: `"DU Cell Reconfiguration request
   without NR CGI is not supported"`. Ours sends `00066C000` = gnb_id 411 << 14 | cell 0.
3. `inter_slice_scheduler::handle_slice_reconfiguration_request` sets the matching
   slice's `cfg.rbs`, which the inter-slice scheduler reads every slot.

A slice that is not in the gNB config (`cell_cfg.slicing`) gets a warning
`No RRM policy member found` and is ignored. So the S-NSSAI in the control
message must match the gNB config exactly, SD included.

### E2SM-RC style 2 / action 6 (alternative actuator)

1. `lib/e2/e2sm/e2sm_rc/e2sm_rc_control_action_du_executor.cpp`
   (`e2sm_rc_control_action_2_6_du_executor`, action ID 6, "Slice-level PRB quota")
   * requires a UE ID in the header (`gNB-DU-UEID`);
   * fails unless min, max and dedicated are all present.
2. `lib/du/du_high/du_manager/procedures/du_ue_ric_configuration_procedure.cpp`
   * takes `rrm_policy_ratio_list[0]` only;
   * sets **that UE's** `pdsch_grant_size_limits` / `pusch_grant_size_limits` to
     `{min_ratio, max_ratio} × nof_prbs`.
3. `lib/scheduler/ue_scheduling/grant_params_selector.cpp` intersects those limits
   with the cell/search-space limits when it sizes a grant for that UE.

So in this release RC 2/6 bounds a single UE's *grant size*. It does not change
the slice's share. The code says so itself:
`// TODO remove when RRM group support is added to scheduler`.

## 2. How the inter-slice scheduler uses min / max / dedicated

`lib/scheduler/slicing/inter_slice_scheduler.cpp`

* **Slices.** It creates a default SRB slice (min = max = all RBs, maximum
  priority), a default DRB slice (0..all RBs), and then one slice per configured
  RRM policy member. A UE's DRB maps to the slice whose S-NSSAI matches its PDU
  session (`lc_cfg.rrm_policy`).
* **Candidates, every slot (DL; UL is similar).** For each slice not yet at its max:
  * if it is below its min, it gets **two** candidates:
    `{current, minRB}` with the *min-RB priority bit set*, and `{minRB, maxRB}` at
    normal priority;
  * otherwise it gets one candidate, `{current, maxRB}`.
* **Priority of a candidate** (`get_prio`, a packed integer, most significant first):
  1. slot distance (in-order PDSCH/PUSCH);
  2. **the min-RB bit**: slices still below min win;
  3. the configured slice `priority` (0..254);
  4. delay: slices not scheduled for a while rise;
  5. round robin.
* **Dedicated RBs.** While a slice is scheduling its min part, its `dedicated`
  RBs are subtracted from the RBs left for later candidates in that slot.
* **Consumption** (`ue_scheduler_impl::run_sched_strategy`). Candidates are popped
  in priority order. Each one gives the intra-slice scheduler (that slice's policy)
  an RB budget of `min(candidate max, RBs left in the cell)`.

**Consequence for the xApp.** min is a *guarantee with priority*, not a
partition. Unused guaranteed RBs fall through to other slices. Above its min, a
slice competes on slice priority, then delay, then round robin. With two
backlogged slices at equal priority, a min of m gives roughly m + (1 − m)/2 of
the cell. This is why the controller's raise gain is 2, and why it keeps an idle
reservation (see DESIGN.md).

## 3. Inside a slice: the UE policy

Each slice has its own `scheduler_policy` (`lib/scheduler/policy/`), either
`scheduler_time_rr` or `scheduler_time_qos`. `time_qos` ranks UEs with a
proportional-fair metric (`compute_pf_metric(estim_rate, avg_rate,
pf_fairness_coeff)`), combined with GBR and priority weights
(`combine_qos_metrics`). The slice's `policy` sub-config in
`cell_cfg.slicing[].sched_cfg.policy` can override the cell default.

## 4. Comparison with my nr-mac-scheduler project

| | srsRAN (release_25_10) | nr-mac-scheduler |
|---|---|---|
| Levels | two: inter-slice candidates, then an intra-slice UE policy per slice | one: UE policy over the whole carrier |
| Round robin | `time_rr` inside a slice; RR is also the last tie-break between slices | `RoundRobinScheduler`: rotating start UE, equal water-filled share of PRBs among hungry UEs |
| Proportional fair | `time_qos`: PF metric with a fairness coefficient, plus GBR and priority weights | `ProportionalFairScheduler`: priority = achievable rate / EWMA average throughput, then greedy fill |
| Resource limits | per-slice min/max/dedicated RBs, per-UE grant-size limits (what RC 2/6 sets) | none: one policy owns all PRBs |
| Granularity | candidates per slot with RB intervals; PDCCH/PUCCH/HARQ constraints | PRB counts per 1 ms slot from CQI → bits/PRB (TS 38.214 table) |

To give nr-mac-scheduler slicing in the srsRAN style, I would:
1. give each UE a slice ID;
2. before the per-slice policy runs, compute each slice's RB budget the same way:
   first fill every backlogged slice up to its min, then share the rest by slice
   priority and RR, capped at max;
3. call the existing RR/PF policy once per slice with that budget (the
   `num_prbs` in `SlotInput`).

`greedy_fill` and the policies would not change. Only the input `num_prbs` and
the UE list per call would.
