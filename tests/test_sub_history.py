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

    def buy(self, id, at, channel="shroud", kind="paid"):
        return {"id": id, "channel": channel, "tier": "Tier 1", "kind": kind, "at": at, "for_other": False}

    def test_earlier_subs_come_in_once(self):
        own = self.own("2099-02-01T00:00:00+00:00", key="twitch|me|shroud|paid|1", kind="paid", received_at="")
        self.app.add_subscriptions([own])
        bought = [self.buy("3", "2099-01-01T00:00:00Z"), self.buy("2", "2025-05-01T00:00:00Z"), self.buy("1", "2025-04-01T00:00:00Z", "enardo")]
        ended = [{"id": "e1", "channel": "Shroud", "tier": "Tier 1"}, {"id": "e2", "channel": "Welyn", "tier": "Tier 2"}]
        self.assertEqual(3, self.app.add_past_subs("me", bought, ended))
        self.assertEqual(0, self.app.add_past_subs("me", bought, ended))
        rows = [(r["channel"], r["kind"], r["at"][:10]) for r in self.app.subscriptions()["history"]]
        self.assertEqual([("shroud", "paid", "2099-01-01"), ("shroud", "paid", "2025-05-01"), ("enardo", "paid", "2025-04-01"),
                          ("Welyn", "ended", "")], rows)
        self.assertEqual([True, False, False, False], sorted((s["active"] for s in self.app.subscriptions()["subscriptions"]), reverse=True))
        self.app._remind_subs()  # rows without an end date are left alone

    def test_a_bought_sub_is_not_mistaken_for_the_prime_one(self):
        self.app.add_subscriptions([self.own("2099-02-01T00:00:00+00:00", received_at="")])
        self.assertEqual(1, self.app.add_past_subs("me", [self.buy("9", "2025-05-01T00:00:00Z")], []))
        self.assertEqual("", next(s for s in self.app.subscriptions()["subscriptions"] if s["kind"] == "prime")["received_at"])


class PastSubsClientTests(unittest.TestCase):
    def test_pages_gifts_for_others_and_prime(self):
        from core.twitch import client as tw
        client = tw.TwitchClient("t", "d", "1", "me")
        def node(id, **more):
            product = {"type": "SUB", "name": "x", "tier": "1000", "owner": {"login": "primetime", "displayName": "PrimeTime"}}
            product.update(more.pop("product", {}))
            return {"cursor": id, "node": dict({"id": id, "purchasedAt": "2025-01-01T00:00:00Z", "isGift": False, "product": product}, **more)}
        pages = {None: ([node("a"), node("b", isGift=True)], True), "b": ([node("c", product={"type": "PRIME"}), node("d", product={"owner": None})], False)}
        asked = []
        def query(text, variables=None):
            asked.append(text)
            edges, more = pages[variables["after"]]
            return {"currentUser": {"paymentTransactions": {"edges": edges, "pageInfo": {"hasNextPage": more}}}}
        client.query = query
        self.assertEqual([("a", "paid", "Tier 1"), ("c", "prime", "Tier 1")], [(s["id"], s["kind"], s["tier"]) for s in client.bought_subs()])
        self.assertNotIn("Amount", asked[0])
        client.query = lambda text, variables=None: {"currentUser": None, "__errors": ["not allowed"]}
        with self.assertRaisesRegex(tw.TwitchError, "not allowed"):
            client.ended_subs()


if __name__ == "__main__":
    unittest.main()
