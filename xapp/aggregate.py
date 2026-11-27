"""Per-UE KPM -> per-slice samples.

srsRAN's KPM metrics carry no slice label (every metric is registered with
NO_LABEL in e2sm_kpm_du_meas_provider_impl.cpp), so the gNB cannot report
"throughput of slice X" directly. Each UE belongs to exactly one slice in this
testbed, so the xApp sums UE-level metrics using a configured UE -> slice map.
"""

from __future__ import annotations

from xapp.model import KpmReport, SliceSample, Tick


def to_tick(report: KpmReport, ue_slice: dict[int, str], cell_prbs: int,
            slice_names: tuple[str, ...] = ("priority", "best_effort")) -> Tick:
    acc: dict[str, list[float]] = {n: [0.0, 0.0, 0.0] for n in slice_names}
    for ue in report.ues:
        name = ue_slice.get(ue.ue_id)
        if name is None:
            continue  # UE not in the map (e.g. reattached with a new F1AP ID): ignored, logged by loop
        a = acc[name]
        a[0] += ue.dl_thp_kbps / 1000.0
        a[1] += ue.dl_prb_used
        a[2] += 1
    slices = {
        n: SliceSample(name=n, dl_mbps=a[0], prb_used=a[1],
                       prb_used_ratio=min(1.0, a[1] / cell_prbs) if cell_prbs else 0.0,
                       n_ues=int(a[2]))
        for n, a in acc.items()
    }
    return Tick(t=report.t, slices=slices)


def unmapped_ues(report: KpmReport, ue_slice: dict[int, str]) -> list[int]:
    return [u.ue_id for u in report.ues if u.ue_id not in ue_slice]
