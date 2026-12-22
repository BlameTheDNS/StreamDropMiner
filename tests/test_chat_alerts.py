"""Danger words, timeouts, followed words, emergency notifications and sub reminders."""
import json
import os
import tempfile
import unittest
import urllib.parse
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from core import config, notify, webpush
from core.service import notifications, points
from core.twitch import miner as m
from tests.test_twitch_miner import make_miner

MOD = "@badges=moderator/1;mod=1;room-id=1 "
OWNER = "@badges=broadcaster/1,subscriber/0;mod=0 "


class ChatAlertTests(unittest.TestCase):
    def setUp(self):
        self.miner, _ = make_miner({"twitch_words": ["giveaway"], "twitch_danger_words": config.DANGER_WORDS})
        self.told = []
        self.miner.on_notify = lambda event, title, message, url="", mention="", critical=False: self.told.append((event, critical))

    def say(self, text, who="viewer", tags="", channel="shroud"):
        self.told.clear()
        self.miner._chat_message(f"{tags}:{who}!{who}@{who}.tmi.twitch.tv PRIVMSG #{channel} :{text}")
        return list(self.told)

    def test_a_warning_is_an_emergency(self):
        danger = [("twitch_danger", True)]
        self.assertEqual(danger, self.say("@MiranoV are you a bot?", "amod", MOD, "b"))
        self.assertEqual(danger, self.say("miranov they ban afk people", channel="c"))

    def test_ordinary_chat_is_not(self):
        self.assertEqual([], self.say("lol ban him"))
        self.assertEqual([], self.say("bandana and robots", "amod", MOD))
        self.assertEqual([], self.say("permanatly banned already", "amod", MOD))
        self.assertEqual([], self.say("yes def bots", "shroud", OWNER))
        self.assertEqual([], self.say("@bob next time it's a ban", "amod", MOD))
        self.assertEqual([], self.say("No links or you get a ban!", "nightbot", MOD))
        self.assertEqual([], self.say("don't ban me", "miranov", MOD))

    def test_a_mention_during_the_pause_still_comes_in(self):
        self.say("miranov lurkers get a ban", "amod", MOD)
        self.assertEqual([], self.say("ban ban", "amod", MOD))
        self.assertEqual([("twitch_mention", False)], self.say("@miranov ban?", "amod", MOD))

    def test_chat_around_a_mention(self):
        kept = {"before": [], "after": []}
        self.miner.on_mention = lambda *args: "id1"
        self.miner.on_around = lambda mention, side, lines: kept[side].extend(line["text"] for line in lines)
        for n in range(7):
            self.say(f"b{n}")
        self.say("elsewhere", channel="other")
        self.say("@miranov hi")
        self.say("elsewhere", channel="other")
        for n in range(7):
            self.say(f"a{n}")
        self.assertEqual(["b2", "b3", "b4", "b5", "b6"], kept["before"])
        self.assertEqual(["a0", "a1", "a2", "a3", "a4"], kept["after"])
        self.assertEqual([], self.miner._chat_waiting)

    def test_old_chat_is_not_around_it(self):
        kept = []
        self.miner.on_mention = lambda *args: "id1"
        self.miner.on_around = lambda *args: kept.append(args)
        now = m.time.time()
        for text, at in (("old", now), ("@miranov hi", now + 7200), ("late", now + 14400)):
            with mock.patch.object(m.time, "time", return_value=at):
                self.say(text)
        self.assertEqual([], kept)

    def test_followed_word_once_per_channel(self):
        self.assertEqual([("twitch_word", False)], self.say("GIVEAWAY now!"))
        self.assertEqual([], self.say("giveaway"))
        self.assertEqual([("twitch_word", False)], self.say("giveaway", channel="other"))

    def test_own_timeout_and_ban(self):
        titles = []
        self.miner.on_notify = lambda event, title, *rest: titles.append((event, title, rest[-1]))
        self.miner._chat_removed("@ban-duration=600;room-id=1 :tmi.twitch.tv CLEARCHAT #shroud :miranov")
        self.miner._chat_removed("@room-id=1 :tmi.twitch.tv CLEARCHAT #shroud :miranov")
        self.miner._chat_removed("@room-id=1 :tmi.twitch.tv CLEARCHAT #shroud :someone")
        self.miner._chat_removed("@room-id=1 :tmi.twitch.tv CLEARCHAT #shroud")
        self.assertEqual([("twitch_danger", "You got a timeout of 10 minutes at shroud", True),
                          ("twitch_danger", "You were banned at shroud", True)], titles)


class EmergencyTests(unittest.TestCase):
    def test_pushover_repeats_until_confirmed(self):
        with mock.patch.object(notify, "_post", return_value=200) as post:
            notify.send_pushover("u", "t", "a", "b", critical=True)
            notify.send_pushover("u", "t", "a", "b")
        loud, normal = (urllib.parse.parse_qs(c.args[1].decode()) for c in post.call_args_list)
        self.assertEqual((["2"], ["60"], ["1800"]), (loud["priority"], loud["retry"], loud["expire"]))
        self.assertNotIn("priority", normal)

    def test_goes_out_at_once_and_everywhere(self):
        app = notifications.NotificationsMixin()
        app.config, app.emit, app._log = SimpleNamespace(notify_pwa_first=True), mock.Mock(), mock.Mock()
        with mock.patch.object(webpush, "devices", return_value=[1]), mock.patch.object(webpush, "send", return_value=1), \
                mock.patch.object(notify, "send_all") as now, mock.patch.object(notify, "queue") as later:
            app._notify("t", "m", event="twitch_danger", platform="twitch", critical=True)
        self.assertTrue(now.call_args.kwargs["critical"])
        later.assert_not_called()
        self.assertTrue(app.emit.call_args.args[0]["critical"])


class SubReminderTests(unittest.TestCase):
    NOW = datetime(2026, 12, 22, 12, tzinfo=timezone.utc)

    def remind(self, *subs, again=False):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "subscriptions.json")
            with open(path, "w") as file:
                json.dump({"subscriptions": [{"key": str(n), "platform": "twitch", "account": "me", "channel": "shroud", "kind": "gift",
                                              **s, "ends_at": (self.NOW + timedelta(hours=s["ends_at"])).isoformat()}
                                             for n, s in enumerate(subs)]}, file)
            app = points.PointsMixin()
            app._notify = mock.Mock()
            with mock.patch.object(points, "SUBSCRIPTIONS_FILE", path):
                app._remind_subs(self.NOW)
                app._remind_subs(self.NOW)  # once per end date
        return [c.args[0] for c in app._notify.call_args_list]

    def test_ends_within_three_days(self):
        self.assertEqual(["Sub to shroud ends soon"], self.remind({"ends_at": 48}))
        self.assertEqual([], self.remind({"ends_at": 100}))
        self.assertEqual([], self.remind({"ends_at": -48}))
        self.assertEqual([], self.remind({"ends_at": 48, "kind": "paid", "renews": True}))
        self.assertEqual([], self.remind({"ends_at": 48}, {"ends_at": 400, "kind": "paid"}))

    def test_prime_free_again(self):
        self.assertEqual(["Prime sub free again"], self.remind({"ends_at": -5, "kind": "prime"}))
        self.assertEqual([], self.remind({"ends_at": -5, "kind": "prime"}, {"ends_at": 700, "kind": "prime", "channel": "x"}))
        self.assertEqual([], self.remind({"ends_at": -200, "kind": "prime"}))


if __name__ == "__main__":
    unittest.main()
