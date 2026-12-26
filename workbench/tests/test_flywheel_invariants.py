import unittest

from core import flywheel


class _RejectingStore:
    def __init__(self):
        self.events = []

    def load_experience(self):
        return [{"id": "EB-001"}]

    def load_flywheel_events(self):
        return list(self.events)

    def append_flywheel(self, event):
        return False


class FlywheelInvariantTests(unittest.TestCase):
    def setUp(self):
        self.event = {
            "event": "consume",
            "agent": "test",
            "ts": "2026-12-26T00:00:00Z",
            "session_id": "property-test",
            "eb_ref": "EB-001",
            "recall_hit": True,
            "changed_decision": False,
            "evidence": "test://append-rejected",
        }

    def test_rejected_ledger_append_never_reports_success(self):
        store = _RejectingStore()
        ok, event_id, rates = flywheel.consume(store, self.event)
        self.assertFalse(ok)
        self.assertEqual(event_id, "")
        self.assertEqual(rates["detail"]["reason"], "append_rejected")
        self.assertEqual(store.events, [])

    def test_repeated_append_rejections_never_create_successful_receipts(self):
        # Deterministic generated repetition checks the invariant over repeated calls.
        for count in range(1, 33):
            store = _RejectingStore()
            event = dict(self.event, session_id="property-test-%d" % count)
            ok, event_id, rates = flywheel.consume(store, event)
            self.assertFalse(ok, "attempt %d reported success" % count)
            self.assertEqual(event_id, "")
            self.assertTrue(rates["detail"]["rejected"])
            self.assertEqual(store.events, [])


if __name__ == "__main__":
    unittest.main()
