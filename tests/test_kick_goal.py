"""Settings, Kick: "Only cases" lets the queue's drops wait; each site has its own games list."""
import json
import os
import queue
import tempfile
import threading
import types
import unittest
from unittest import mock

from core import config as config_module
from core.service.queue import QueueMixin


class OnlyCasesTests(unittest.TestCase):
    def app(self, kick_drops):
        app = QueueMixin()
        app._lock, app._actions = threading.RLock(), queue.Queue()
        app.queue_running = True
        app.config = types.SimpleNamespace(kick_drops=kick_drops, accounts=[{"id": "me"}], save=lambda: None, parallel_accounts=True,
                                           items=[{"id": "1", "account_id": "me", "url": "https://kick.com/x", "is_manual_link": True}])
        app.workers, app._starting_lanes, app._offline_until, app._last_checkpoint = {}, {}, {}, {}
        app._ignored_finishes, app._start_wait_timer, app._status = set(), None, "Running"
        app.saved = []
        app._save_worker_progress = lambda item_id, reason=None: app.saved.append(item_id)
        app._emit_state = lambda: None
        app._log = app._log_item = app._notify = lambda *a, **k: None
        app._farm_enabled = app._cookies_valid = lambda *a: True
        app._farm_waiting_status = lambda: "Checking reward cases"
        app._streamer_name_from_url = lambda url: url
        app._find_item_index = lambda item_id: 0 if item_id == "1" else None
        app._drop_has_ended, app._drop_has_started = lambda item: False, lambda item: True
        return app

    def test_the_queue_waits(self):
        app = self.app(False)
        app._run_queue_from(0)
        self.assertTrue(app._actions.empty())
        self.assertEqual((True, "Checking reward cases"), (app.queue_running, app._status))
        app = self.app(True)
        app._run_queue_from(0)
        self.assertEqual(("start_item", "1"), app._actions.get_nowait())

    def test_a_playing_drop_stops_with_its_progress_saved(self):
        app = self.app(False)
        stopped = threading.Event()
        app.workers["1"] = types.SimpleNamespace(stop=stopped.set)
        app._kick_drops_changed()
        self.assertTrue(stopped.wait(2))
        self.assertEqual((["1"], {}, {"1"}), (app.saved, app.workers, app._ignored_finishes))


class GamesListTests(unittest.TestCase):
    def load(self, data):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "config.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump(data, file)
            with mock.patch.object(config_module, "CONFIG_FILE", path):
                return config_module.Config()

    def test_the_old_list_counts_for_both(self):
        config = self.load({"auto_add_games": ["Rust"]})
        self.assertEqual((["Rust"], ["Rust"]), (config.auto_add_games, config.twitch_games))
        config.auto_add_games.append("GTA")
        self.assertEqual(["Rust"], config.twitch_games)

    def test_after_that_they_are_separate(self):
        config = self.load({"auto_add_games": ["Rust"], "twitch_games": []})
        self.assertEqual([], config.twitch_games)


if __name__ == "__main__":
    unittest.main()
