#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Headless multi-UE ZMQ "channel" between one srsRAN gNB and N srsUEs.

This is a no-GUI re-implementation of multi_ue_scenario.grc from the srsRAN
multi-UE tutorial (docs.srsran.com, srsUE tutorial, "Multi-UE Emulation").
The block graph is the same as the .grc file (checked by parsing it):

  downlink: gNB TX  (REQ source tcp://127.0.0.1:2000)
            -> throttle(samp_rate / slow_down_ratio)
            -> per UE: multiply_const(10^(-pathloss_dB/20)) -> REP sink (UE RX port)
  uplink:   per UE: REQ source (UE TX port) -> multiply_const(pathloss)
            -> add (all UEs) -> REP sink tcp://127.0.0.1:2001 (gNB RX)

Ports follow the tutorial table: gNB TX 2000 / RX 2001, UE k TX 2k01 / RX 2k00.
Unlike the GUI version it takes path loss as CLI arguments and runs until
SIGINT/SIGTERM, so the testbed can start and stop it unattended.

Start order (from the tutorial): gNB and ALL UEs first, then this broker.
Restart the broker whenever the network is restarted.

Requires GNU Radio with gr-zeromq (Ubuntu: apt install gnuradio).
"""

from __future__ import annotations

import argparse
import signal
import sys
import threading

ZMQ_TIMEOUT_MS = 100  # zmq_timeout variable in the .grc
ZMQ_HWM = -1  # zmq_hwm variable in the .grc


def ue_ports(k: int) -> tuple[str, str]:
    """(UE TX address, UE RX address) for 1-based UE index k, per the tutorial."""
    return f"tcp://127.0.0.1:{2000 + 100 * k + 1}", f"tcp://127.0.0.1:{2000 + 100 * k}"


def build(n_ues: int, samp_rate: float, slow_down: float, path_loss_db: list[float]):
    from gnuradio import blocks, gr, zeromq  # imported lazily: only needed on the testbed host

    tb = gr.top_block("multi_ue_broker")
    gnb_tx = zeromq.req_source(gr.sizeof_gr_complex, 1, "tcp://127.0.0.1:2000",
                               ZMQ_TIMEOUT_MS, False, ZMQ_HWM)
    gnb_rx = zeromq.rep_sink(gr.sizeof_gr_complex, 1, "tcp://127.0.0.1:2001",
                             ZMQ_TIMEOUT_MS, False, ZMQ_HWM)
    throttle = blocks.throttle(gr.sizeof_gr_complex, samp_rate / slow_down, True)
    adder = blocks.add_vcc(1)
    tb.connect(gnb_tx, throttle)
    tb.connect(adder, gnb_rx)

    for k in range(1, n_ues + 1):
        gain = 10 ** (-path_loss_db[k - 1] / 20.0)
        tx_addr, rx_addr = ue_ports(k)
        ue_rx = zeromq.rep_sink(gr.sizeof_gr_complex, 1, rx_addr, ZMQ_TIMEOUT_MS, False, ZMQ_HWM)
        ue_tx = zeromq.req_source(gr.sizeof_gr_complex, 1, tx_addr, ZMQ_TIMEOUT_MS, False, ZMQ_HWM)
        dl_gain = blocks.multiply_const_cc(gain)
        ul_gain = blocks.multiply_const_cc(gain)
        tb.connect(throttle, dl_gain, ue_rx)
        tb.connect(ue_tx, ul_gain, (adder, k - 1))
    return tb


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--ues", type=int, default=2)
    ap.add_argument("--samp-rate", type=float, default=11.52e6, help="matches gNB/UE srate")
    ap.add_argument("--slow-down", type=float, default=4.0,
                    help="throttle divisor; the tutorial default is 4")
    ap.add_argument("--path-loss-db", type=float, nargs="*", default=None,
                    help="one value per UE (default 0 dB for all, so slices see equal channels)")
    args = ap.parse_args(argv)

    pl = args.path_loss_db or [0.0] * args.ues
    if len(pl) != args.ues:
        ap.error("--path-loss-db needs one value per UE")

    tb = build(args.ues, args.samp_rate, args.slow_down, pl)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    tb.start()
    print(f"broker running: {args.ues} UEs, slow_down={args.slow_down}, path_loss_db={pl}",
          flush=True)
    stop.wait()
    tb.stop()
    tb.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
