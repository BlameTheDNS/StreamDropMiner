"""Chat mentions: kept over a restart, and a tap opens the channel."""
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.service import notifications, twitch


class Backend(twitch.TwitchMixin, notifications.NotificationsMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self.config = SimpleNamespace(notifications=True)
        self.logs, self.events = [], []

    def _log(self, message, *_args, **_kwargs):
        self.logs.append(message)

    def emit(self, event):
        self.events.append(event)


class MentionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "twitch", "mentions.json")
        patcher = mock.patch.object(twitch, "MENTIONS_FILE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_back_in_the_log_after_a_restart(self):
        Backend()._twitch_mention("mantax", "shroud", "hey @me")
        after = Backend()
        after._twitch_old_mentions()
        self.assertEqual(1, len(after.logs))
        self.assertIn("mantax mentioned you at shroud: hey @me", after.logs[0])

    def test_old_ones_stay_out_and_the_file_stays_small(self):
        app = Backend()
        with mock.patch.object(twitch.time, "time", return_value=time.time() - 8 * 86400):
            app._twitch_mention("a", "b", "old")
        app._twitch_old_mentions()
        self.assertEqual([], app.logs)
        for n in range(twitch.MENTIONS_KEPT + 5):
            app._twitch_mention("a", "b", str(n))
        self.assertEqual(twitch.MENTIONS_KEPT, len(app._twitch_mentions()))

    def test_a_broken_file_is_ignored(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as file:
            file.write("{")
        self.assertEqual([], Backend()._twitch_mentions())

    def test_the_address_goes_to_every_channel(self):
        app, url = Backend(), "https://www.twitch.tv/shroud"
        with mock.patch.object(notifications.webpush, "devices", return_value=[1]), \
                mock.patch.object(notifications.webpush, "send", return_value=1) as push, \
                mock.patch.object(notifications.notify, "queue") as rest:
            app._notify("t", "hey", event="twitch_mention", platform="twitch", url=url)
            for _ in range(100):
                if push.called:
                    break
                time.sleep(0.02)
        self.assertEqual(url, app.events[0]["url"])
        self.assertEqual(url, push.call_args.kwargs["url"])
        self.assertEqual(f"hey\n{url}", rest.call_args.args[2])


if __name__ == "__main__":
    unittest.main()
