"""Quiet hours: held messages, emergencies and the morning summary."""
import os
import tempfile
import threading
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest import mock

from core import notify, webpush
from core.config import SETTINGS
from core.service import notifications, quiet


def config(**values):
    return SimpleNamespace(**{"quiet_hours": True, "quiet_from": "23:00", "quiet_until": "08:00", "quiet_emergency": "once",
                              "quiet_summary": True, "notifications": True, "notify_events": {}, "notify_batch_seconds": 0,
                              "notify_pwa_first": False, "discord_webhook": "https://discord.com/api/webhooks/1/abc",
                              "pushover_user": "u", "pushover_token": "t", **values})


class ClockTests(unittest.TestCase):
    def quiet(self, hour, minute=0, **values):
        return quiet.quiet_now(config(**values), datetime(2026, 12, 22, hour, minute))

    def test_over_midnight(self):
        self.assertEqual([False, True, True, True, False],
                         [self.quiet(22, 59), self.quiet(23), self.quiet(3), self.quiet(7, 59), self.quiet(8)])

    def test_within_a_day_off_and_equal(self):
        self.assertTrue(self.quiet(14, quiet_from="13:00", quiet_until="15:00"))
        self.assertFalse(self.quiet(15, quiet_from="13:00", quiet_until="15:00"))
        self.assertFalse(self.quiet(3, quiet_hours=False))
        self.assertFalse(self.quiet(8, quiet_from="08:00", quiet_until="08:00"))

    def test_saved_values_are_checked(self):
        read = SETTINGS["quiet_from"][1]
        self.assertEqual(["07:30", "23:00", "23:00", "23:00"], [read("7:30"), read("25:00"), read("x"), read(None)])
        self.assertEqual("once", SETTINGS["quiet_emergency"][1]("nonsense"))


class App(notifications.NotificationsMixin, quiet.QuietMixin):
    def __init__(self, **values):
        self.config, self.emit, self._log = config(**values), mock.Mock(), mock.Mock()
        self._quiet_lock = threading.RLock()
        self.series = [[1, 1000], [2, 5200]]

    def _points_channels(self):
        return [("me", "shroud")]

    def _read_points(self, _account, _channel):
        return self.series, []


class NightTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.night = True
        self.posts = []
        for patch in (mock.patch.object(quiet, "HELD_FILE", os.path.join(folder.name, "quiet_held.json")),
                      mock.patch.object(quiet, "quiet_now", lambda *_: self.night),
                      mock.patch.object(notifications, "quiet_now", lambda *_: self.night),
                      mock.patch.object(webpush, "devices", return_value=[{"endpoint": "x"}])):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("send_discord", "send_pushover"):
            patch = mock.patch.object(notify, name, side_effect=lambda *a, _n=name: self.posts.append((_n, *a)))
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(webpush, "send", side_effect=lambda title, text, **k: self.posts.append(("push", title, text)) or 1)
        patch.start()
        self.addCleanup(patch.stop)

    def test_waits_and_comes_as_one_summary(self):
        app = App()
        app._notify("Drop claimed", "Hoodie", "drop_claimed")
        app._notify("Drop claimed", "Cap", "drop_claimed")
        app._notify("bob mentions you", "hey", "twitch_mention", "twitch")
        app._quiet_tick()
        self.assertEqual([], self.posts)
        self.assertTrue(all(c.args[0]["quiet"] for c in app.emit.call_args_list))
        again = App()  # a restart at night loses nothing
        self.night = False
        with mock.patch.object(again, "_points_since", return_value=4200):
            again._quiet_tick()
            again._quiet_tick()  # only once
        text = "2 drops claimed, 1 mention, +4,200 Twitch points"
        self.assertEqual([("push", "While it was quiet", text)], [p for p in self.posts if p[0] == "push"])
        self.assertEqual(3, len(self.posts))
        self.assertTrue(all(text in p for p in self.posts))
        self.assertNotIn("quiet", again.emit.call_args.args[0])

    def test_each_channel_gets_only_its_own_events(self):
        app = App(notify_events={"drop_claimed": {"discord": False}})
        app._notify("Drop claimed", "Hoodie", "drop_claimed")
        self.night = False
        app._quiet_tick()
        self.assertEqual({"push", "send_pushover"}, {p[0] for p in self.posts})

    def test_nothing_missed_or_no_summary_wanted_sends_nothing(self):
        for values, message in (({}, False), ({"quiet_summary": False}, True)):
            app, self.night = App(**values), True
            app._quiet_tick()
            if message:
                app._notify("Drop claimed", "Hoodie", "drop_claimed")
            self.night = False
            app._quiet_tick()
        self.assertEqual([], self.posts)

    def test_points_count_from_the_start_of_the_night(self):
        self.assertEqual(4200, App()._points_since(1))
        self.assertEqual(0, App()._points_since(0))  # a channel seen first at night is no gain

    def emergency(self, choice):
        app = App(quiet_emergency=choice)
        with mock.patch.object(notify, "send_all") as now:
            app._notify("Warning by bob", "ban him", "twitch_danger", "twitch", critical=True)
        return app, now

    def test_emergency_once_or_repeating(self):
        for choice, level in (("once", "once"), ("repeat", True)):
            _app, now = self.emergency(choice)
            self.assertEqual(level, now.call_args.kwargs["critical"])

    def test_emergency_waits_and_is_first_in_the_morning(self):
        app, now = self.emergency("morning")
        now.assert_not_called()
        app._notify("Drop claimed", "Hoodie", "drop_claimed")
        self.night = False
        with mock.patch.object(app, "_points_since", return_value=0):
            app._quiet_tick()
        self.assertEqual("Twitch · Warning by bob: ban him\n1 drop claimed", self.posts[0][2])


class PriorityTests(unittest.TestCase):
    def test_once_does_not_repeat(self):
        with mock.patch.object(notify, "_post", return_value=200) as post:
            notify.send_pushover("u", "t", "a", "b", critical="once")
        self.assertIn(b"priority=1", post.call_args.args[1])
        self.assertNotIn(b"retry", post.call_args.args[1])

    def test_every_event_has_a_place_in_the_summary(self):
        missing = set(notify.EVENTS) - set(quiet.COUNTED) - set(quiet.IN_FULL) - {"update_available"}  # that one is named in full
        self.assertEqual(set(), missing)

    def test_long_night_stays_short(self):
        held = [{"event": "login_needed", "title": "Login needed", "message": "x" * 300}] * 40
        self.assertLessEqual(len(quiet.summary(held)), quiet.MESSAGE_LENGTH)


if __name__ == "__main__":
    unittest.main()
