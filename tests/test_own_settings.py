"""Settings: global ones, and accounts with their own."""
import json
import os
import queue
import tempfile
import threading
import unittest
from unittest import mock

from core import account_settings, config as config_module
from core.service.farm import FarmMixin
from core.service.own_settings import OwnSettingsMixin
from core.service.planner import PlannerMixin
from core.service.queue import QueueMixin
from core.service.reward_cases import RewardCasesMixin
from core.service.twitch import TwitchMixin
from core.twitch.miner import cares_about, drops_mode, wanted_campaigns


class App(OwnSettingsMixin, QueueMixin, FarmMixin, RewardCasesMixin, PlannerMixin, TwitchMixin):
    def __init__(self, config):
        self.config, self._lock, self._actions = config, threading.RLock(), queue.Queue()
        self.queue_running, self.workers, self.farm_workers = False, {}, {}
        self._twitch_miners, self._farm_paused, self._farm_retry_at = {}, set(), {}
        self._reward_pending, self._shutting_down, self.synced = {}, False, []
        self._start_wait_timer, self._account_name = None, lambda i: i
        self._find_item_index = lambda i: None
        self._emit_state = lambda: None
        self._log = self._notify = lambda *a, **k: None

    def state(self):
        return {"account_settings": self.own_settings_state()}

    def _twitch_settings_changed(self, login):
        self.synced.append(login)


class OwnSettingsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "config.json")
        patch = mock.patch.object(config_module, "CONFIG_FILE", self.path)
        patch.start()
        self.addCleanup(patch.stop)
        self.config = config_module.Config()
        self.config.twitch_accounts = [{"login": "main"}, {"login": "farmer"}]
        self.config.twitch_games = ["Rust"]
        self.app = App(self.config)

    def change(self, account="twitch:farmer", **payload):
        result = self.app.set_account_settings({"id": account, **payload})
        self.assertTrue(result["ok"], result)
        return result["account_settings"][account]

    def test_only_one_game_on_one_account(self):
        row = self.change(values={"twitch_drops_mode": "games", "twitch_games": ["Overwatch 2"]})
        self.assertEqual(["twitch_drops_mode", "twitch_games", "twitch_points"], row["own"])
        farmer, main = self.app._twitch_settings("farmer"), self.app._twitch_settings("main")
        self.assertEqual(("games", ["Overwatch 2"], False), (drops_mode(farmer), farmer["auto_add_games"], farmer["twitch_points"]))
        self.assertEqual(("auto", ["Rust"], True), (drops_mode(main), main["auto_add_games"], main["twitch_points"]))

        drop = {"claimed": False, "subs": 0, "required": 60, "current": 0, "starts_at": "", "ends_at": ""}
        campaigns = {i: {"id": i, "game": game, "connected": True, "ends_at": "", "drops": [drop]}
                     for i, game in (("ow", "Overwatch 2"), ("rust", "Rust"))}
        farmer["twitch_added_drops"] = ["rust"]  # added by hand: for the accounts that do more
        self.assertEqual([("ow", True)], [(c["id"], anywhere) for c, anywhere in wanted_campaigns(campaigns, farmer)])
        self.assertFalse(cares_about(campaigns["rust"], farmer))

    def test_the_rest_follows_the_global_settings(self):
        self.change(values={"twitch_chat": False})
        self.config.twitch_follow_raids = False
        settings = self.app._twitch_settings("farmer")
        self.assertEqual((False, False), (settings["twitch_chat"], settings["twitch_follow_raids"]))
        self.assertEqual([], self.change(reset=["twitch_chat"])["own"])
        self.assertTrue(self.app._twitch_settings("farmer")["twitch_chat"])

    def test_points_come_back_after_only_my_games(self):
        self.change(values={"twitch_drops_mode": "games"})
        self.assertTrue(self.change(values={"twitch_drops_mode": "all"})["values"]["twitch_points"])
        self.change(values={"twitch_drops_mode": "games"})
        self.assertEqual([], self.change(reset=["twitch_drops_mode"])["own"])
        self.assertTrue(self.change(values={"twitch_drops_mode": "games", "twitch_points": True})["values"]["twitch_points"])

    def test_saved_cleaned_and_forgotten(self):
        self.change(values={"twitch_games": ["Overwatch 2"], "nonsense": 1, "twitch_drops_mode": "nonsense"})
        with open(self.path, encoding="utf-8") as file:
            self.assertEqual({"twitch:farmer": {"twitch_games": ["Overwatch 2"]}}, json.load(file)["account_settings"])
        self.assertEqual({"twitch:farmer": {"twitch_games": ["Overwatch 2"]}}, config_module.Config().account_settings)
        account_settings.forget(self.config, "twitch:farmer")
        self.assertEqual({}, self.config.account_settings)
        self.assertFalse(self.app.set_account_settings({"id": "twitch:gone"})["ok"])

    def test_a_new_account_waits_until_you_chose(self):
        kick = self.config.add_account("Kicker")
        self.config.twitch_accounts.append({"login": "new"})
        self.config.accounts_to_set_up.append("twitch:new")
        item = {"account_id": kick}
        self.app.queue_running, self.app._reward_pending = True, {kick: True}
        self.assertFalse(self.app._drops_wanted(item) or self.app._farm_wanted(kick) or self.app._auto_add_account())
        self.assertEqual("set_up", self.app.twitch_accounts_state()[-1]["state"])
        with mock.patch("core.service.twitch.TokenStore") as store, mock.patch("core.service.twitch.TwitchMiner") as miner:
            store.return_value.load.return_value = {"access_token": "x"}
            self.app._twitch_sync_miners()
            self.assertEqual(["farmer", "main"], sorted(self.app._twitch_miners))
            self.change("twitch:new", set_up=True)
            self.app._twitch_sync_miners()
            self.assertIn("new", self.app._twitch_miners)
            self.assertEqual(3, miner.call_count)
        self.change(kick, set_up=True)
        self.assertTrue(self.app._drops_wanted(item) and self.app._farm_wanted(kick))
        self.assertEqual(kick, self.app._auto_add_account())
        self.assertEqual([], self.config.accounts_to_set_up)

    def test_kick_accounts_each_do_their_own_thing(self):
        one, two = self.config.add_account("One"), self.config.add_account("Two")
        self.config.accounts_to_set_up.clear()
        self.app.queue_running, self.app._reward_pending = True, {one: True, two: True}
        self.change(two, values={"kick_goal": "cases"})
        self.assertEqual((True, False), (self.app._drops_wanted({"account_id": one}), self.app._drops_wanted({"account_id": two})))
        self.change(two, values={"kick_goal": "drops"})
        self.assertEqual((True, False), (self.app._farm_wanted(one), self.app._farm_wanted(two)))
        self.config.auto_claim_rewards = False  # globally off, but this one wants cases
        self.change(two, values={"kick_goal": "both"})
        self.assertEqual((False, True), (self.app._farm_wanted(one), self.app._farm_wanted(two)))

    def test_new_drops_go_to_the_account_with_that_game(self):
        one, two = self.config.add_account("One"), self.config.add_account("Two")
        self.config.accounts_to_set_up.clear()
        self.config.auto_add_games = ["Rust", "Overwatch 2"]
        self.config.account_settings = {two: {"auto_add_games": ["Overwatch 2"]}}
        added = []

        def add(campaign, account):
            added.append((campaign["id"], account))
            self.config.items.append({"id": campaign["id"], "campaign_id": campaign["id"], "account_id": account})
            return True

        self.app._add_or_update_campaign, self.app._campaign_has_ended = add, lambda c: False
        self.app._sync_after_add = lambda: None
        campaigns = [{"id": "r", "game": "Rust"}, {"id": "o", "game": "Overwatch 2"}]
        self.assertEqual(2, self.app._auto_add_drops(campaigns))
        self.assertEqual([("o", two), ("r", one)], added)
        self.config.items.clear()  # removed ones stay away
        self.config.account_settings.clear()
        self.assertEqual(1, self.app._auto_add_drops(campaigns))  # the global list never had this one


if __name__ == "__main__":
    unittest.main()
