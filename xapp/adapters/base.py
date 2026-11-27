"""The interface the rest of the xApp sees. Real RIC and fake adapters implement it."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from xapp.model import KpmReport, SlicePolicy

ReportCallback = Callable[[KpmReport], None]


class E2Adapter(Protocol):
    def subscribe_kpm(self, on_report: ReportCallback) -> None:
        """Start periodic per-UE KPM reports; call on_report for each one."""

    def send_slice_policy(self, policies: Sequence[SlicePolicy]) -> None:
        """Apply slice PRB quotas. Raises on a send error."""

    def run(self) -> None:
        """Block and process E2 messages until stopped."""

    def stop(self) -> None: ...
