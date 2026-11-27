"""The interface the rest of the xApp sees. Real RIC and fake adapters implement it."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Callable, Protocol  # noqa: UP035 - runtime alias below must work on Python 3.8

from xapp.model import KpmReport, SlicePolicy

# Evaluated at runtime (not an annotation), so it must use typing.Callable:
# collections.abc.Callable[...] is only subscriptable from Python 3.9, and the
# RIC's python_xapp_runner image is Python 3.8.
ReportCallback = Callable[[KpmReport], None]


class E2Adapter(Protocol):
    def subscribe_kpm(self, on_report: ReportCallback) -> None:
        """Start periodic per-UE KPM reports; call on_report for each one."""

    def send_slice_policy(self, policies: Sequence[SlicePolicy]) -> None:
        """Apply slice PRB quotas. Raises on a send error."""

    def run(self) -> None:
        """Block and process E2 messages until stopped."""

    def stop(self) -> None: ...
