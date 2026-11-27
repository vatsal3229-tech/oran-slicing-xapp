"""Slice-level cell simulator: a stand-in for the testbed when no Linux host is
available. It produces KPM-like reports and accepts slice PRB policies through
the same FakeE2Adapter interface the xApp tests use. It is NOT a model of
srsRAN's internals; see docs/DESIGN.md, 'Simulator'."""
