"""What the Subscriptions page tells about a channel's earlier subs."""

import os
import tempfile
import unittest
from unittest import mock

from core.service import points


class SubHistoryTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(points, "SUBSCRIPTIONS_FILE", os.path.join(folder.name, "subs.json"))
        patch.start()
        self.addCleanup(patch.stop)
        self.app = points.PointsMixin()
        self.app.emit = lambda event: None

    def own(self, ends, **more):
        return dict({"key": "twitch|me|shroud|prime|1", "platform": "twitch", "kind": "prime", "account": "me", "channel": "shroud",
                     "tier": "Tier 1", "gifter": "", "received_at": "2026-01-01T00:00:00+00:00", "ends_at": ends,
                     "renews": True, "update": True}, **more)

    def test_renewals_are_kept(self):
        self.app.add_subscriptions([self.own("2026-02-01T00:00:00+00:00")])
        self.app.add_subscriptions([self.own("2026-02-01T00:00:00+00:00")])
        self.app.add_subscriptions([self.own("2026-02-01T05:00:00+00:00")])  # the same time, told a bit differently
        self.app.add_subscriptions([self.own("2026-03-01T00:00:00+00:00")])
        self.app.add_subscriptions([self.own("2026-04-01T00:00:00+00:00")])
        result = self.app.subscriptions()
        self.assertEqual(1, len(result["subscriptions"]))
        self.assertEqual([("2026-03-01", "2026-04-01", True), ("2026-02-01", "2026-03-01", True), ("2026-01-01", "2026-02-01", False)],
                         [(r["at"][:10], r["ends_at"][:10], r["renewal"]) for r in result["history"]])

    def test_gifts_and_own_subs_together(self):
        gift = {"key": "g", "platform": "twitch", "kind": "gift", "account": "me", "channel": "shroud", "tier": "Tier 1",
                "gifter": "Bob", "received_at": "", "ends_at": "2025-12-01T00:00:00+00:00"}
        self.app.add_subscriptions([gift, self.own("2026-02-01T00:00:00+00:00")])
        self.assertEqual([("prime", ""), ("gift", "Bob")], [(r["kind"], r["gifter"]) for r in self.app.subscriptions()["history"]])


if __name__ == "__main__":
    unittest.main()
