# Pinned versions

Every config key, metric name and log pattern in this repo was checked against
the source at these exact commits. `scripts/fetch_upstream.sh` checks them out.

| Component | Repo | Ref | Commit | Notes |
|---|---|---|---|---|
| srsRAN Project (gNB) | github.com/srsran/srsRAN_Project | tag `release_25_10` | `d2f4b70dda8e2c557d5b05a0ac5f92dbddda19bc` | `main` is archived: HEAD (`6ee24f9`, 2026-06-01) contains only a README pointing to OCUDU. `release_25_10` is the last release with code. |
| srsRAN 4G (srsUE) | github.com/srsran/srsRAN_4G | `master` | `cc8f48a78464c4f1ac70201073279296caa827fd` | Commit date 2026-11-09. srsUE's 5G support is no longer actively developed (srsRAN docs). |
| O-RAN SC RIC for srsRAN | github.com/srsran/oran-sc-ric | `main` | `621ade26251f69a4ad079ba98bb708d8e5aeeb98` | RIC images: O-RAN SC `i-release` (e2term 6.0.4, e2mgr 6.0.4, submgr 0.10.1, appmgr 0.5.7, dbaas 0.6.4), see its `.env`. |
| Open5GS (5G core) | github.com/open5gs/open5gs | tag `v2.7.0` | `83e35bb2de7e67646fdba849580184422b10006a` | Built inside the container by `srsRAN_Project/docker/docker-compose.yml` (`OPEN5GS_VERSION: "v2.7.0"`). Cloned here only to read slice config formats. |
| srsRAN multi-UE tutorial files | docs.srsran.com (srsUE tutorial, "Multi-UE Emulation") | fetched 2026-11-27 | n/a | `multi_ue_scenario.grc`, `ue1_zmq.conf`, `ue2_zmq.conf`, `gnb_zmq.yaml`, `subscriber_db.csv`. |

## Host versions

Fill these in from the first real testbed run (`testbed versions` prints them):

| Item | Value |
|---|---|
| OS / kernel | _placeholder: not yet run on a Linux host_ |
| gcc / cmake | _placeholder_ |
| libzmq | _placeholder_ |
| GNU Radio | _placeholder_ |
| Docker / Compose | _placeholder_ |
| iperf3 | _placeholder_ |

## Development host used so far

Code, unit tests, controller replay tests and simulator runs were done on
Windows 11 with Python 3.13 (no Linux host available yet). CI runs the same
tests on `ubuntu-latest` with Python 3.10 and 3.12.
