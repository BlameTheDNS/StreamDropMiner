"""Skip on a Main menu card leaves only that card's channel."""
import threading
import unittest
from types import SimpleNamespace

from core.service.queue import QueueMixin
from core.service.twitch import TwitchMixin


class Miner:
    def __init__(self, channel):
        self.channel = channel

    def skip_drop_channel(self):
        name, self.channel = self.channel, ""
        return name


class Backend(QueueMixin, TwitchMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self._twitch_miners = {"One": Miner("shroud"), "two": Miner("summit1g")}
        self.workers, self.farm_workers = {}, {}
        self.queue_current_item_id = None
        self.config = SimpleNamespace(items=[])
        self.kick = []

    def state(self):
        return {}

    def _find_item_index(self, _item_id):
        return None


class SkipTests(unittest.TestCase):
    def test_only_that_twitch_account(self):
        app = Backend()
        app._skip_kick_creator = lambda payload: self.fail("Kick must keep watching")
        self.assertTrue(app.skip_creator({"twitch_account": "one"})["ok"])
        self.assertEqual(("", "summit1g"), (app._twitch_miners["One"].channel, app._twitch_miners["two"].channel))
        self.assertFalse(app.skip_creator({"twitch_account": "one"})["ok"])  # nothing left to skip

    def test_a_kick_card_leaves_twitch_alone(self):
        app = Backend()
        app._skip_kick_creator = lambda payload: app.kick.append(payload["item_id"]) or {"ok": True}
        self.assertTrue(app.skip_creator({"item_id": "drop"})["ok"])
        self.assertEqual((["drop"], "shroud"), (app.kick, app._twitch_miners["One"].channel))

    def test_a_card_that_just_ended_skips_nothing_else(self):
        app = Backend()
        app.workers = {"other": object()}
        self.assertFalse(app.skip_creator({"item_id": "gone"})["ok"])
        self.assertEqual({"other"}, set(app.workers))

    def test_without_a_target_both_sites_skip(self):
        app = Backend()
        self.assertTrue(app.skip_creator()["ok"])
        self.assertEqual(["", ""], [m.channel for m in app._twitch_miners.values()])


if __name__ == "__main__":
    unittest.main()
