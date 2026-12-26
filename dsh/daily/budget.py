"""The phase-1 Guard, reused as a local budget fence (not a lease).

The shared day job has no production registration in phase 2.  We therefore
call ``Guard`` with a local heartbeat callback that can only say "the process
is still inside its own wall-clock budget"; it is not a lease, an
authorization or a receipt.
"""

from __future__ import annotations

import time

from dsh.guard import Guard

from .util import DailyError


class Budget:
    """A Guard around one CLI/step.  It never opens or renews a lease."""

    def __init__(self, document: dict, *, wall=time.time, monotonic=time.monotonic):
        self.wall = wall
        self.deadline = float(document["deadlineEpoch"])
        self.guard = Guard(self.deadline, lambda: True, wall=wall, monotonic=monotonic)
        self.guard.renew = self._renew

    def _renew(self):
        # A local heartbeat, explicitly not a remote lease or approval.
        return True

    def __enter__(self):
        self.guard.__enter__()
        return self

    def __exit__(self, *exc):
        self.guard.__exit__(*exc)

    def tick(self):
        self.guard.tick()

    def allowed(self) -> bool:
        return self.guard.allowed()

    def require_input(self) -> None:
        """Call immediately before an input; read-only reconciliation is free."""
        if not self.allowed():
            reason = self.guard.reason or "budget"
            raise DailyError("budget_expired:" + str(reason))

    def remaining(self) -> float:
        return max(0.0, self.guard.stop_at - self.guard.clock())

    def wrap(self, host):
        """The phase-1 bounded port: per-dispatch permit, read-only capture."""
        return self.guard.wrap(host)
