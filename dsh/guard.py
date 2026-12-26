"""Bounded operations for a local probe. No SMEDC client, live lease or scheduler."""

import math
from threading import Event, Thread
import time


class Guard:
    """Fence each input, including after blocking observations and renewal.

    renew is an injected, bounded probe callback, not a permission grant.
    The monotonic clock prevents wall-clock rollback extending the original budget.
    """
    ttl = 120
    interval = 30

    def __init__(self, deadline, renew, *, wall=time.time, monotonic=time.monotonic):
        if not math.isfinite(deadline):
            raise ValueError("invalid_deadline")
        self.wall, self.clock = wall, monotonic
        self.deadline = deadline
        self.start = monotonic()
        self.stop_at = self.start + max(0, deadline - wall())
        self.renew = renew
        self.expires = self.start + self.ttl
        self.next_renewal = self.start + self.interval
        self.stop = Event()
        self.reason = None

    def cancel(self, reason="cancelled"):
        self.reason = self.reason or reason
        self.stop.set()

    def allowed(self):
        now = self.clock()
        if self.wall() >= self.deadline or now >= self.stop_at:
            self.cancel("deadline")
        elif now >= self.expires:
            self.cancel("lease_expired")
        return not self.stop.is_set()

    def tick(self):
        """Use one heartbeat owner. A late response cannot revive a stopped probe."""
        if not self.allowed() or self.clock() < self.next_renewal:
            return
        sent = self.clock()
        try:
            renewed = self.renew()
        except Exception:
            renewed = False
        if not self.allowed() or renewed is not True:
            self.cancel("renewal_failed")
            return
        self.expires = sent + self.ttl
        self.next_renewal = sent + self.interval

    def _heartbeat(self):
        while self.allowed():
            until = min(self.next_renewal, self.stop_at, self.expires)
            if self.stop.wait(max(0, until - self.clock())):
                return
            self.tick()

    def __enter__(self):
        self.worker = Thread(target=self._heartbeat, daemon=True)
        self.worker.start()
        return self

    def __exit__(self, *_):
        self.cancel("closed")
        self.worker.join(timeout=1)

    def wrap(self, host):
        """The host must also enforce the supplied deadline at its actual input API."""
        guard = self

        class BoundedPort:
            def observe(self):
                # Reconciliation is read-only even after cancellation.
                return host.observe()

            def capture(self, event, path, wait_seconds):
                return guard.allowed() and host.capture(event, path, wait_seconds)

            def dispatch(self, event, method, deadline, permit):
                def may_send():
                    return guard.allowed() and permit() and guard.wall() < deadline

                if not may_send():
                    return "stopped"
                return host.dispatch(event, method, min(deadline, guard.deadline), may_send)

        return BoundedPort()
