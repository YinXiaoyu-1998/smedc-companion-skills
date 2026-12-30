"""No credentials, host API or real clicks in this test suite."""
import unittest
from unittest.mock import Mock
from dsh.guard import Guard
from dsh.probe import replay


class GuardTests(unittest.TestCase):
    def setUp(self):
        self.elapsed = 0
        self.wall = 0
        self.renew = Mock(return_value=True)
        self.g = Guard(180, self.renew, monotonic=lambda: self.elapsed, wall=lambda: self.wall)
        self.host = Mock()
        self.port = self.g.wrap(self.host)

    def test_replay_persists_uncertain_click_until_readback(self):
        proof = replay()
        self.assertTrue(proof["ok"], proof)
        self.assertEqual(proof["clicks"], {"export": 1})

    def test_rollback_and_forward_jump_cannot_reopen_budget(self):
        self.wall = 180
        self.assertFalse(self.g.allowed())
        self.wall = 1
        self.assertFalse(self.g.allowed())
        self.port.dispatch(None, "window", 400, lambda: True)
        self.host.dispatch.assert_not_called()

    def test_monotonic_budget_and_lease_expiry(self):
        for self.elapsed in (30, 60, 90, 120, 150):
            self.g.tick()
        self.elapsed = 180
        self.assertFalse(self.g.allowed())
        self.assertEqual(self.g.reason, "deadline")

    def test_no_late_renewal_or_queued_input_after_cancel(self):
        self.elapsed = 120
        self.g.tick()
        self.renew.assert_not_called()
        self.assertEqual(self.g.reason, "lease_expired")
        self.assertFalse(self.port.capture(None, None, 45))
        self.port.dispatch(None, "window", 400, lambda: True)
        self.host.dispatch.assert_not_called()

    def test_renewal_failure_and_cancellation_are_sticky(self):
        for terminate in (False, True):
            with self.subTest(terminate=terminate):
                self.elapsed = 0
                g = Guard(180, self.renew, monotonic=lambda: self.elapsed, wall=lambda: self.wall)
                if terminate:
                    g.cancel()
                else:
                    self.renew.side_effect = TimeoutError
                self.elapsed = 30
                g.tick()
                self.assertEqual(g.reason, "cancelled" if terminate else "renewal_failed")
                self.assertEqual(g.wrap(self.host).dispatch(None, "window", 190, lambda: True), "stopped")
                self.host.dispatch.assert_not_called()

    def test_cancel_during_permission_prompt_fences_final_click(self):
        clicks = []

        def prompt(event, method, deadline, permit):
            self.assertTrue(permit())
            self.g.cancel()
            if permit():
                clicks.append(method)
            return "stopped"

        self.host.dispatch.side_effect = prompt
        self.port.dispatch(None, "foreground", 200, lambda: True)
        self.host.dispatch.assert_called_once()
        self.assertFalse(clicks)

    def test_expired_while_renewing(self):
        def slow():
            self.elapsed = 125
            return True

        self.renew.side_effect = slow
        self.elapsed = 30
        self.g.tick()
        self.assertFalse(self.g.allowed())
        self.assertEqual(self.g.reason, "lease_expired")
