"""Closed-loop slicing xApp: E2SM-KPM in, slice PRB policy out.

Layers (no E2 code outside xapp/adapters/):
  adapters/   E2 adapter: KPM subscription + slice PRB control (real RIC, or fake)
  aggregate   per-UE KPM report -> per-slice sample (UE->slice map)
  controller  pure function: recent slice history -> decision (or none)
  decision_log  every action + the metrics that triggered it (JSONL)
  loop        wires the above together for one KPM report at a time
"""
