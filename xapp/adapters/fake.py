"""Fake E2 adapter: feeds KPM reports from a source (trace or simulator) and
records the policies the xApp sends. Lets the whole xApp run in tests."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence

from xapp.adapters.base import ReportCallback
from xapp.model import KpmReport, SlicePolicy


class FakeE2Adapter:
    def __init__(self, reports: Iterable[KpmReport] | Callable[[], KpmReport | None],
                 on_policy: Callable[[float, Sequence[SlicePolicy]], None] | None = None,
                 fail_sends: int = 0):
        self._source = reports
        self._cb: ReportCallback | None = None
        self._on_policy = on_policy
        self._fail_sends = fail_sends
        self.sent: list[tuple[float, tuple[SlicePolicy, ...]]] = []
        self._now = 0.0
        self._running = False

    def subscribe_kpm(self, on_report: ReportCallback) -> None:
        self._cb = on_report

    def send_slice_policy(self, policies: Sequence[SlicePolicy]) -> None:
        if self._fail_sends > 0:
            self._fail_sends -= 1
            raise ConnectionError("fake RMR send failure")
        self.sent.append((self._now, tuple(policies)))
        if self._on_policy:
            self._on_policy(self._now, policies)

    def run(self) -> None:
        assert self._cb is not None, "subscribe_kpm first"
        self._running = True
        if callable(self._source):
            while self._running:
                r = self._source()
                if r is None:
                    break
                self._now = r.t
                self._cb(r)
        else:
            for r in self._source:
                if not self._running:
                    break
                self._now = r.t
                self._cb(r)
        self._running = False

    def stop(self) -> None:
        self._running = False
