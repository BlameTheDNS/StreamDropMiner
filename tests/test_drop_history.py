"""Rewards > Drops: the history of claimed drops."""
import unittest

from core.service.drop_history import claimed_rewards
from backend_patch import patch_backend
from test_stability import make_backend


def campaign(cid, *rewards, **extra):
    return {"id": cid, "name": f"Campaign {cid}", "category": {"name": "Rust", "image_url": "g.png"},
            "rewards": list(rewards), **extra}


def reward(rid, claimed=True):
    return {"id": rid, "name": f"Reward {rid}", "image_url": f"{rid}.png", "claimed": claimed}


class DropHistoryTests(unittest.TestCase):
    def make(self):
        backend = make_backend([])
        backend.config.accounts = [{"id": "a1", "name": "Main"}]
        backend._account_name = lambda account_id: "Main" if account_id == "a1" else "Unknown"
        self.events = []
        backend.emit = self.events.append
        return backend

    def test_only_claimed_rewards_count(self):
        progress = [campaign("c1", reward("r1"), reward("r2", claimed=False)), {"id": None}, "junk"]
        self.assertEqual(["r1"], [r["id"] for _, r in claimed_rewards(progress)])

    def test_first_fill_has_no_date_later_claims_do(self):
        backend = self.make()
        self.assertEqual(1, backend._record_drops("a1", claimed_rewards([campaign("c1", reward("r1"))])))
        self.assertEqual("", backend._drop_history[0]["claimed_at"])
        backend._record_drops("a1", [(campaign("c2"), reward("r2"))], by_miner=True)
        first = backend.drop_history()["history"][0]
        self.assertEqual(("Reward r2", "Rust", "Main", "kick", True),
                         (first["reward"], first["game"], first["account"], first["platform"], first["by_miner"]))
        self.assertTrue(first["claimed_at"])
        self.assertEqual("drop_history", self.events[-1]["type"])

    def test_a_bare_twitch_row_gets_the_full_details_later(self):
        backend = self.make()
        bare = {"key": "twitch|me|b1", "platform": "twitch", "reward": "Hoodie", "campaign": "Hoodie", "image": "",
                "campaign_id": "", "game": "Rust", "game_image": "", "claimed_at": "2026-12-01T10:00:00+00:00"}
        self.assertEqual(1, backend._add_drop_entries([bare]))
        full = dict(bare, reward="Hazmat Hoodie", campaign="Rust Twitch Drops 42", image="h.png", campaign_id="c9",
                    game_image="box.png", claimed_at="2026-12-01T10:03:00+00:00")
        self.assertEqual(0, backend._add_drop_entries([full]))
        row = backend.drop_history()["history"][0]
        self.assertEqual(("Hazmat Hoodie", "Rust Twitch Drops 42", "h.png", "box.png", "2026-12-01T10:00:00+00:00"),
                         (row["reward"], row["campaign"], row["image"], row["game_image"], row["claimed_at"]))
        self.assertEqual("drop_history", self.events[-1]["type"])

    def test_a_twitch_reward_you_get_again_counts_again(self):
        backend = self.make()
        row = {"key": "twitch|me|b1", "platform": "twitch", "reward": "Voucher", "claimed_at": "2026-09-01T10:00:00+00:00"}
        rows = [row, dict(row, claimed_at="2026-09-02T10:00:00Z"), dict(row, claimed_at="2026-09-09T10:00:00Z")]
        self.assertEqual(3, backend._add_drop_entries(rows))
        self.assertEqual(3, len({e["key"] for e in backend._drop_history}))
        self.assertEqual(0, backend._add_drop_entries(rows))
        self.assertEqual(3, len(backend._drop_history))
        # claimed twice in a row, and twice at the very same time: Twitch lists every one of them
        rows += [dict(row, claimed_at="2026-09-09T10:01:00Z"), dict(row, claimed_at="2026-09-09T10:01:00Z")]
        self.assertEqual(2, backend._add_drop_entries(rows))
        self.assertEqual(0, backend._add_drop_entries(rows))
        self.assertEqual(5, len({e["key"] for e in backend._drop_history}))

    def test_the_old_miners_log_does_not_double_a_drop(self):
        backend = self.make()

        def row(key, at, **extra):
            return {"key": f"twitch|me|{key}", "platform": "twitch", "account_id": "twitch:me", "reward": "Polar Bear Hammer",
                    "claimed_at": f"2026-12-18T{at}:00+00:00", **extra}

        backend._add_drop_entries([row("log1", "11:46"), row("log2", "11:47"), row("log3", "15:00")])
        backend._add_drop_entries([row("b1", "11:45", image="h.png", game="Rust")])
        # the ones Twitch tells about itself go, a claim at another time stays
        self.assertEqual({"twitch|me|b1", "twitch|me|log3"}, {e["key"] for e in backend._drop_history})
        self.assertEqual(0, backend._add_drop_entries([row("b1", "11:45", image="h.png", game="Rust")]))
        self.assertEqual(2, len(backend._drop_history))

    def test_the_old_log_puts_rewards_together_or_uses_the_drops_name(self):
        backend = self.make()
        base = {"platform": "twitch", "account_id": "twitch:me", "claimed_at": "2026-12-18T11:46:00+00:00"}
        log = [dict(base, key="twitch|me|l1", reward="Hat, Hoodie"), dict(base, key="twitch|me|l2", reward="Spray v2", campaign="Cool Spray"),
               dict(base, key="twitch|me|l3", reward="Hat, Gone")]
        own = [dict(base, key=f"twitch|me|{n}", reward=n, image="x.png") for n in ("Hat", "Hoodie", "Cool Spray")]
        backend._add_drop_entries(log + own)
        self.assertEqual({"Hat", "Hoodie", "Cool Spray", "Hat, Gone"}, {e["reward"] for e in backend._drop_history})

    def test_link_and_count_reach_a_saved_row(self):
        backend = self.make()
        row = {"key": "twitch|me|b1", "platform": "twitch", "reward": "Unit", "claimed_at": "2026-12-01T10:00:00+00:00", "count": 1}
        backend._add_drop_entries([row])
        self.assertEqual(0, backend._add_drop_entries([dict(row, count=2, link="https://example.test/news")]))
        self.assertEqual((2, "https://example.test/news"), tuple(backend._drop_history[0][k] for k in ("count", "link")))

    def test_each_reward_is_recorded_once(self):
        backend = self.make()
        pair = (campaign("c1"), reward("r1"))
        backend._record_drops("a1", [pair])
        self.assertEqual(0, backend._record_drops("a1", [pair], by_miner=True))
        self.assertEqual(1, len(backend._drop_history))

    def test_after_the_first_fill_new_claims_get_a_date(self):
        backend = self.make()
        backend._record_drops("a1", [])  # first fill: nothing claimed yet
        backend._record_drops("a1", [(campaign("c1"), reward("r1"))])
        self.assertTrue(backend._drop_history[0]["claimed_at"])

    def test_details_fall_back_to_the_queued_drop(self):
        backend = self.make()
        backend.config.items = [{"campaign_id": "c9", "campaign_name": "Sunset Drop", "game": "GTA V", "game_image": "x"}]
        backend._record_drops("a1", [({"id": "c9"}, reward("r9"))], by_miner=True)
        entry = backend._drop_history[0]
        self.assertEqual(("Sunset Drop", "GTA V", "x"), (entry["campaign"], entry["game"], entry["game_image"]))

    def test_fill_reads_every_account_through_the_api(self):
        backend = self.make()
        answer = (200, {"data": [campaign("c1", reward("r1"), reward("r2"))]})
        with patch_backend("kick_api_request", return_value=answer) as request:
            backend._fill_drop_history()
        self.assertEqual(2, len(backend._drop_history))
        self.assertEqual("a1", request.call_args.kwargs["account_id"])

    def test_claiming_records_what_was_claimed(self):
        backend = self.make()
        backend.config.items = [{"id": "i1", "campaign_id": "c1", "campaign_name": "Drop"}]
        backend._find_campaign_index = lambda cid: 0
        backend._log_item = lambda *a, **k: None
        backend._notify = lambda *a, **k: None
        backend._drop_title_for_item = lambda item: "Drop"
        result = {"claimed": 1, "rewards": [(campaign("c1"), reward("r1"))], "driver": None}
        with patch_backend("claim_available_drops", return_value=result):
            backend._start_claim("c1", "a1")
            for _ in range(50):
                if backend._drop_history:
                    break
                import time
                time.sleep(0.02)
        self.assertEqual("Reward r1", backend._drop_history[0]["reward"])
        self.assertTrue(backend._drop_history[0]["by_miner"])

    def test_old_drops_keep_their_campaign_dates_and_sort_by_them(self):
        backend = self.make()
        june = campaign("c1", reward("r1"), starts_at="2026-06-11T20:00:00Z", ends_at="2026-06-21T23:00:00Z")
        july = campaign("c2", reward("r2"), starts_at="2026-07-01T00:00:00Z", ends_at="2026-07-10T00:00:00Z")
        backend._record_drops("a1", claimed_rewards([june, july]))
        entries = backend.drop_history()["history"]
        self.assertEqual(["r2", "r1"], [e["key"].rsplit("|", 1)[1] for e in entries])
        self.assertEqual(("", "2026-06-21T23:00:00Z"), (entries[1]["claimed_at"], entries[1]["campaign_ends_at"]))
        backend._record_drops("a1", [(campaign("c3"), reward("r3"))], by_miner=True)
        self.assertEqual("Reward r3", backend.drop_history()["history"][0]["reward"])  # claimed now: newest

    def test_entries_without_dates_get_them_on_the_next_fill(self):
        backend = self.make()
        backend._drop_history = [{"key": "kick|a1|c1|r1", "reward": "Old", "claimed_at": ""}]
        backend._drop_history_filled = {"a1"}
        with_dates = campaign("c1", reward("r1"), starts_at="2026-06-11T20:00:00Z", ends_at="2026-06-21T23:00:00Z")
        self.assertEqual(0, backend._record_drops("a1", claimed_rewards([with_dates])))
        self.assertEqual("2026-06-21T23:00:00Z", backend._drop_history[0]["campaign_ends_at"])
        self.assertEqual("drop_history", self.events[-1]["type"])

    def test_the_same_reward_twice_in_one_batch_is_one_entry(self):
        backend = self.make()
        pair = (campaign("c1"), reward("r1"))
        self.assertEqual(1, backend._record_drops("a1", [pair, pair], by_miner=True))


if __name__ == "__main__":
    unittest.main()
