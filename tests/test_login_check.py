"""Check logins (Kick and Twitch), and Twitch campaigns that are fully claimed."""
import threading
import unittest
from unittest import mock

from core.service import checks
from core.service.twitch import TwitchMixin
from core.twitch import client as tw
from tests.test_twitch_miner import DropClient, DropTests, campaign

FAR = "2099-01-01T00:00:00Z"


class App(checks.ChecksMixin):
    def __init__(self, kick="ok", twitch=True):
        self._lock = threading.RLock()
        self.config = mock.Mock(accounts=[{"id": "K1", "name": "Snuggie"}])
        self._account_checks, self._kick = {}, kick
        self._twitch_miners = {}
        self._twitch, self.events = twitch, []

    def emit(self, event):
        self.events.append(event)

    def state(self):
        return {"items": []}

    def _twitch_accounts(self):
        return [{"login": "dutch"}] if self._twitch else []

    def _twitch_settings(self):
        return {}

    def _check_accounts(self, only=None):
        self._account_checks[only] = {"login": self._kick}


def twitch_client(blocked=False):
    client = mock.Mock()
    client.follows.return_value = [{}, {}]
    client.check_watch_time.side_effect = tw.Blocked("spade.twitch.tv") if blocked else None
    client.check_watch_time.return_value = None
    return client


class LoginCheckTests(unittest.TestCase):
    def run_check(self, app, payload=None, client=None, miner=None, sign_in=None):
        if miner:
            app._twitch_miners["dutch"] = miner
        saved = {"access_token": "t", "device_id": "d", "user_id": "1", "login": "dutch"}
        with mock.patch.object(checks.kick_viewer, "available", return_value=True), \
                mock.patch.object(checks.kick_viewer, "can_watch"), \
                mock.patch.object(checks, "kick_api_request", return_value=(200, {"data": []})), \
                mock.patch.object(checks.TwitchMiner, "signed_in", side_effect=sign_in, return_value=saved), \
                mock.patch.object(checks.tw, "TwitchClient", return_value=client or twitch_client()), \
                mock.patch.object(checks, "LIVE_WAIT_SECONDS", 0):
            result = app.check_accounts(payload)
        return {a["id"]: {t["key"]: (t["state"], t["note"]) for t in a["tests"]} for a in result["checks"]}

    def miner(self, live=True):
        miner = mock.Mock(live=live, state="running", error="")
        miner.signed_in.return_value = {"access_token": "t", "device_id": "d", "user_id": "1", "login": "dutch"}
        return miner

    def test_both_sites_and_every_step_is_told(self):
        app = App()
        rows = self.run_check(app, {"check_id": "x"}, miner=self.miner())
        self.assertEqual({"K1", "twitch:dutch"}, set(rows))
        self.assertEqual({"ok"}, {state for tests in rows.values() for state, _ in tests.values()})
        self.assertEqual("2 channels", rows["twitch:dutch"]["follows"][1])
        self.assertTrue(all(e["type"] == "login_check" and e["check_id"] == "x" for e in app.events))
        self.assertEqual([False, True], [app.events[0]["done"], app.events[-1]["done"]])
        self.assertEqual("wait", app.events[0]["accounts"][0]["tests"][0]["state"])

    def test_blocked_watch_time_and_no_live_connection(self):
        rows = self.run_check(App(), {"only": "twitch:Dutch"}, twitch_client(blocked=True), self.miner(live=False))
        self.assertEqual(["twitch:dutch"], list(rows))
        self.assertEqual("bad", rows["twitch:dutch"]["watch"][0])
        self.assertIn("spade.twitch.tv", rows["twitch:dutch"]["watch"][1])
        self.assertEqual("bad", rows["twitch:dutch"]["live"][0])

    def test_dead_logins_skip_the_rest(self):
        rows = self.run_check(App(kick="expired"), sign_in=tw.SignInNeeded("Sign in again."))
        self.assertEqual(["bad", "skip", "skip"], [s for s, _ in rows["K1"].values()])
        self.assertEqual(["bad", "skip", "skip", "skip"], [s for s, _ in rows["twitch:dutch"].values()])

    def imports(self, app, only, miner=None, wait=0):
        with mock.patch.object(checks, "IMPORT_WAIT_SECONDS", wait):
            self.run_check(app, {"only": only, "import": True, "check_id": "x"}, miner=miner)
        return {t["key"]: (t["state"], t["note"]) for t in app.events[-1]["accounts"][0]["imports"]}

    def test_data_of_an_added_twitch_account(self):
        app, miner = App(), self.miner()
        app.subscriptions = lambda: {"history": [{"platform": "twitch", "account": "dutch"}, {"platform": "kick", "account": "dutch"}]}
        miner.loaded = {"channels": ("ok", "58"), "points": ("ok", "12.40M in 51 channels"), "drops": ("skip", "Off"),
                        "claimed": ("bad", "no list"), "subs": ("ok", "")}
        self.assertEqual({"in_channels": ("ok", "58"), "in_points": ("ok", "12.40M in 51 channels"), "in_drops": ("skip", "Off"),
                          "in_claimed": ("bad", "no list"), "in_subs": ("ok", "1")}, self.imports(app, "twitch:dutch", miner))

    def test_slow_data_and_a_dead_login(self):
        miner = self.miner()
        miner.loaded = {"channels": ("ok", "58")}
        rows = self.imports(App(), "twitch:dutch", miner)
        self.assertEqual([("ok", "58")] + [("skip", "Still coming in")] * 4, list(rows.values()))
        self.assertEqual({("skip", "Not read")}, set(self.imports(App(kick="expired"), "k1").values()))

    def test_data_of_an_added_kick_account(self):
        app = App()
        app._check_accounts = lambda only=None: app._account_checks.update({only: {"login": "ok", "level": 12, "streak": 9}})
        app._account_name = lambda i: "Snuggie"
        app._record_drops = mock.Mock()
        app.config.auto_add_games, app.config.farm_channel = [], ""
        app._reward_checked, app._reward_open = {"K1"}, {"K1": [{}, {}]}
        app._sync_kick_subs = lambda i, name: None
        rows = self.imports(app, "k1")
        self.assertEqual([("ok", "Level 12 \u00b7 9 day streak"), ("ok", "0"), ("ok", "2 open")], list(rows.values())[:3])
        self.assertEqual("bad", rows["in_subs"][0])
        app._record_drops.assert_called_once()

    def test_a_plain_check_has_no_imports(self):
        app = App()
        self.run_check(app, {"only": "k1"})
        self.assertEqual([], app.events[-1]["accounts"][0]["imports"])

    def test_twitch_switched_off_is_not_a_problem(self):
        rows = self.run_check(App())
        self.assertEqual("skip", rows["twitch:dutch"]["live"][0])


class ClaimedTests(unittest.TestCase):
    def sync(self, campaigns, awards, progress=None):
        client = DropClient(campaigns, progress)
        client.drop_inventory = lambda: (client.progress, [
            {"id": i, "name": i, "image": "", "game": "Rust", "at": at} for i, at in awards])
        miner, _ = DropTests.miner(DropTests(), client)
        miner._sync_drops()
        return miner

    def claimed(self, miner):
        return {c: [d["claimed"] for d in found["drops"]] for c, found in miner.campaigns.items()}

    def test_finished_campaign_is_not_new_again(self):
        rust = campaign("c1", "Rust", "1", FAR, [("d1", "Hoodie", 60), ("d2", "Hat", 120)])
        miner = self.sync([rust], [("b-d1", "2026-12-05T10:00:00Z"), ("b-d2", "2026-12-06T10:00:00Z")])
        self.assertEqual({"c1": [True, True]}, self.claimed(miner))

    def test_a_reward_from_before_the_campaign_does_not_count(self):
        rust = campaign("c1", "Rust", "1", FAR, [("d1", "Hoodie", 60)])
        self.assertEqual({"c1": [False]}, self.claimed(self.sync([rust], [("b-d1", "2026-11-05T10:00:00Z")])))

    def test_same_reward_in_two_campaigns_stays_open(self):
        one, two = (campaign(c, "Rust", "1", FAR, [(d, "Crate", 60)]) for c, d in (("c1", "d1"), ("c2", "d2")))
        two["drops"][0]["benefits"][0]["id"] = "b-d1"
        self.assertEqual({"c1": [False], "c2": [False]},
                         self.claimed(self.sync([one, two], [("b-d1", "2026-12-05T10:00:00Z")])))

    def test_twitchs_own_progress_wins(self):
        rust = campaign("c1", "Rust", "1", FAR, [("d1", "Hoodie", 60)])
        progress = {"d1": {"current": 5, "claimed": False, "instance_id": "", "campaign_id": "c1"}}
        self.assertEqual({"c1": [False]}, self.claimed(self.sync([rust], [("b-d1", "2026-12-05T10:00:00Z")], progress)))

    def test_unlisted_campaign_comes_from_the_history(self):
        app = TwitchMixin()
        app._lock = threading.RLock()
        entry = {"key": "k", "account_id": "twitch:dutch", "campaign_id": "c9", "campaign": "Old", "reward": "Hat",
                 "campaign_ends_at": FAR}
        app._drop_history = [entry, dict(entry, campaign_id="c1"), dict(entry, campaign_id="c8", campaign_ends_at="2020-01-01"),
                             dict(entry, campaign_id="c7", account_id="twitch:other")]
        shown = app._with_claimed({"login": "dutch", "campaigns": [{"id": "c1"}]})
        self.assertEqual(["c1", "c9"], [c["id"] for c in shown["campaigns"]])
        self.assertTrue(shown["campaigns"][1]["drops"][0]["claimed"])

    def test_only_the_first_import_is_shown(self):
        app = TwitchMixin()
        app._lock = threading.RLock()
        app._drop_history = [{"account_id": "twitch:dutch", "reward": "From the old log", "image": "", "by_miner": True}]
        told = []
        app.emit = lambda e: told.append((e["import"]["state"], e["import"].get("found")))
        app._twitch_drops_import("dutch", "reading")
        app._drop_history.append({"account_id": "twitch:dutch", "reward": "Hat", "image": "x.png", "by_miner": False})
        app._twitch_drops_import("dutch", "done", 401, 401)
        for _ in range(2):
            app._twitch_drops_import("dutch", "reading")
            app._twitch_drops_import("dutch", "done", 401, 0)
        self.assertEqual([("reading", 0), ("done", 401), ("hidden", None)], told)
        self.assertEqual({}, app._twitch_imports)

    def test_campaigns_without_rewards_are_claimed_when_you_got_something(self):
        app = TwitchMixin()
        app._lock = threading.RLock()

        def empty(cid, name, game, starts="2026-12-15T00:00:00Z"):
            return {"id": cid, "name": name, "game": game, "starts_at": starts, "ends_at": FAR, "drops": []}

        def got(reward, game, at):
            return {"key": reward, "account_id": "twitch:dutch", "reward": reward, "game": game, "claimed_at": at,
                    "image": "x.png"}

        app._drop_history = [got("Rustmas 2026", "Rust", "2026-12-22T10:00:00Z"), got("Snowman AR", "Rust", "2026-12-18T10:00:00Z"),
                             got("Cuddly Seafoam Grrgle", "", "2026-12-19T10:00:00Z"), got("Old skin", "Minecraft", "2026-10-01T10:00:00Z")]
        shown = app._with_claimed({"login": "dutch", "campaigns": [
            empty("r1", "Rustmas 2026", "Rust"), empty("r2", "Rustmas 2026", "Rust", "2026-12-20T00:00:00Z"),
            empty("w", "Cuddly Seafoam Grrgle", "World of Warcraft"), empty("m", "Snowball Showdown", "Minecraft")]})
        self.assertEqual([["Snowman AR"], ["Rustmas 2026"], ["Cuddly Seafoam Grrgle"], []],
                         [[d["name"] for d in c["drops"]] for c in shown["campaigns"]])
        self.assertEqual("x.png", shown["campaigns"][0]["game_image"])


if __name__ == "__main__":
    unittest.main()
