| Scenario | Mode | Runs | Priority target miss rate | Best-effort thp (× cap) | Priority thp (× cap) | Control actions | Reaction time (s) |
|---|---|---|---|---|---|---|---|
| best_effort_only | fixed split | 5 | n/a (no priority traffic) | 1.00 ± 0.02 | 0.00 ± 0.00 | 0.00 ± 0.00 | n/a |
| best_effort_only | xApp (closed loop) | 5 | n/a (no priority traffic) | 1.00 ± 0.02 | 0.00 ± 0.00 | 0.00 ± 0.00 | n/a |
| both_full_load | fixed split | 5 | 1.7% ± 1.2% | 0.38 ± 0.01 | 0.62 ± 0.01 | 0.00 ± 0.00 | 1.00 ± 0.00 (5/5 onsets reached) |
| both_full_load | xApp (closed loop) | 5 | 5.4% ± 2.4% | 0.40 ± 0.02 | 0.60 ± 0.00 | 4.80 ± 0.84 | 3.80 ± 2.28 (5/5 onsets reached) |
| bursty_priority | fixed split | 5 | 3.0% ± 2.5% | 0.76 ± 0.01 | 0.24 ± 0.00 | 0.00 ± 0.00 | 1.10 ± 0.15 (30/30 onsets reached) |
| bursty_priority | xApp (closed loop) | 5 | 4.3% ± 3.0% | 0.76 ± 0.01 | 0.24 ± 0.00 | 4.00 ± 0.71 | 1.43 ± 0.30 (30/30 onsets reached) |
| priority_channel_drop | fixed split | 5 | 62.3% ± 0.6% | 0.38 ± 0.01 | 0.51 ± 0.01 | 0.00 ± 0.00 | 1.00 ± 0.00 (5/5 onsets reached) |
| priority_channel_drop | xApp (closed loop) | 5 | 12.4% ± 1.4% | 0.26 ± 0.01 | 0.58 ± 0.01 | 6.40 ± 1.67 | 3.80 ± 2.28 (5/5 onsets reached) |
| priority_step | fixed split | 5 | 2.0% ± 3.0% | 0.72 ± 0.02 | 0.28 ± 0.01 | 0.00 ± 0.00 | 1.00 ± 0.00 (5/5 onsets reached) |
| priority_step | xApp (closed loop) | 5 | 10.0% ± 1.7% | 0.73 ± 0.02 | 0.27 ± 0.01 | 4.00 ± 2.24 | 4.20 ± 1.79 (5/5 onsets reached) |

Source: **simulator**. Tolerance 10%. Mean ± sample std-dev over runs. Throughput as a fraction of calibrated cell capacity.
