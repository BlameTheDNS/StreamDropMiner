"""The Following page: reading the lists, and following or unfollowing several without pushing a site."""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.service import following as f
from core.twitch import client as tw


class Backend(f.FollowingMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self.config = SimpleNamespace(accounts=[{"id": "k1", "name": "Me"}], twitch_favourites=["shroud"])
        self._twitch_miners, self.events, self.logs = {}, [], []

    def _twitch_accounts(self):
        return [{"login": "me", "name": "Me"}]

    def emit(self, event):
        self.events.append(event)

    def _log(self, message, *_args, **_kwargs):
        self.logs.append(message)

    def run(self, payload):
        """Start a change, wait for it and return the finished job."""
        answer = self.following_change(payload)
        assert answer.get("started"), answer
        for thread in threading.enumerate():
            if thread.name.startswith("following-"):
                thread.join(10)
        return self._following_job(payload["site"])


class ParseTests(unittest.TestCase):
    def test_names_and_links(self):
        self.assertEqual((["shroud", "xqc", "b0aty"], []),
                         f.parse_channels("Shroud, https://www.twitch.tv/xqc?x=1\n@b0aty shroud", "twitch"))
        self.assertEqual((["some-one"], []), f.parse_channels("kick.com/Some-One/videos", "kick"))

    def test_the_other_site_and_nonsense_are_named(self):
        self.assertEqual(([], ["https://kick.com/xqc", "a-b"]), f.parse_channels("https://kick.com/xqc a-b", "twitch"))


class FollowingTests(unittest.TestCase):
    def setUp(self):
        self.app = Backend()
        patcher = mock.patch.object(f, "PAUSE_SECONDS", (0, 0))
        patcher.start()
        self.addCleanup(patcher.stop)

    def kick(self, answer):
        calls = []

        def request(url, method="GET", **_kwargs):
            calls.append((method, url.split("/channels/")[1]))
            return answer(method, url)
        patcher = mock.patch.object(f.api, "kick_api_request", request)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def test_kick_list_with_pages_and_last_stream(self):
        def answer(_method, url):
            if "/videos" in url:
                return 200, [{"created_at": "2026-10-01 10:00:00"}, {"created_at": "2026-11-01 10:00:00"}]
            if "cursor=7" in url:
                return 200, {"channels": [{"channel_slug": "b", "user_username": "B"}], "nextCursor": None}
            return 200, {"channels": [{"channel_slug": "a", "user_username": "A", "is_live": True, "viewer_count": 5}], "nextCursor": 7}
        self.kick(answer)
        self.assertEqual(["a", "b"], [c["slug"] for c in self.app.following({"site": "kick"})["channels"]])
        for thread in threading.enumerate():
            if thread.name == "kick-last-live":
                thread.join(5)
        live, offline = self.app.following({"site": "kick"})["channels"]
        self.assertEqual((True, 5, None), (live["live"], live["viewers"], live["last_live"]))
        self.assertEqual("2026-11-01T10:00:00Z", offline["last_live"])
        self.assertEqual("following", self.app.events[-1]["type"])

    def test_signed_out_says_so(self):
        self.kick(lambda *_: (401, None))
        answer = self.app.following({"site": "kick"})
        self.assertIn("Sign in", answer["problem"])
        self.assertEqual([], answer["channels"])

    def test_kick_unfollow_goes_on_after_a_missing_channel(self):
        calls = self.kick(lambda _m, url: (404 if "/b/" in url else 200, None))
        job = self.app.run({"site": "kick", "account": "k1", "follow": False, "channels": ["a", "b", "c"]})
        self.assertEqual([("DELETE", "a/follow"), ("DELETE", "b/follow"), ("DELETE", "c/follow")], calls)
        self.assertEqual((2, ["b"], "", True), (job["done"], [x["channel"] for x in job["failed"]], job["stopped"], job["finished"]))

    def test_following_on_kick_is_left_to_you(self):
        calls = self.kick(lambda *_: (200, None))
        self.app._following_lists = {("kick", "k1"): (0, [{"slug": "a"}])}
        answer = self.app.following_change({"site": "kick", "account": "k1", "follow": True, "text": "a kick.com/B c"})
        self.assertEqual((False, ["b", "c"]), (answer["started"], answer["open"]))
        self.assertEqual([], calls)

    def test_stops_when_kick_refuses(self):
        calls = self.kick(lambda *_: (429, None))
        job = self.app.run({"site": "kick", "account": "k1", "follow": False, "text": "a b c"})
        self.assertEqual([("DELETE", "a/follow")], calls)
        self.assertIn("(429)", job["stopped"])

    def test_stops_after_three_failures_in_a_row(self):
        calls = self.kick(lambda *_: (500, None))
        self.assertIn("in a row", self.app.run({"site": "kick", "account": "k1", "follow": False, "text": "a b c d e"})["stopped"])
        self.assertEqual(3, len(calls))

    def test_stop_button(self):
        self.kick(lambda *_: (200, None))
        with mock.patch.object(f, "PAUSE_SECONDS", (30, 30)):
            self.app.following_change({"site": "kick", "account": "k1", "follow": False, "text": "a b"})
            self.assertIn("still busy", self.app.following_change({"site": "kick", "account": "k1", "follow": False, "text": "c"})["problem"])
            self.app.following_stop({"site": "kick"})
            for thread in threading.enumerate():
                if thread.name.startswith("following-"):
                    thread.join(5)
        job = self.app._following_job("kick")
        self.assertEqual((1, True, "You stopped it."), (job["done"], job["finished"], job["stopped"]))

    def test_nothing_starts_without_a_good_request(self):
        calls = self.kick(lambda *_: (200, None))
        self.app._following_lists = {("kick", "k1"): (0, [{"slug": "a"}])}
        base = {"site": "kick", "account": "k1", "follow": True}
        for extra in ({"text": ""}, {"text": "A"}, {"text": "twitch.tv/shroud"}, {"text": " ".join(f"c{n}" for n in range(51))}):
            answer = self.app.following_change({**base, **extra})
            self.assertFalse(answer["started"])
            self.assertTrue(answer["problem"])
        self.assertFalse(self.app.following_change({**base, "account": "other", "text": "b"})["ok"])
        self.assertEqual([], calls)

    def twitch(self, set_follow):
        client = SimpleNamespace(
            follows=lambda: [{"id": "1", "login": "shroud", "name": "shroud"}, {"id": "2", "login": "old", "name": "Old"}],
            channel_details=lambda logins: {n: {"id": f"id-{n}", "name": n, "live": n == "shroud", "last_live": "2025-01-01T00:00:00Z"}
                                            for n in logins if n != "gone"},
            set_follow=set_follow)
        miner = SimpleNamespace(client=client, channels={"1": SimpleNamespace(login="shroud", balance=900)}, follows_changed=mock.Mock())
        self.app._twitch_miners["me"] = miner
        return miner

    def test_twitch_list_has_points_and_favourites(self):
        self.twitch(None)
        shroud, old = self.app.following({"site": "twitch"})["channels"]
        self.assertEqual((True, 900, True, "1"), (shroud["live"], shroud["points"], shroud["favourite"], shroud["id"]))
        self.assertEqual((None, False, "2025-01-01T00:00:00Z"), (old["points"], old["favourite"], old["last_live"]))

    def test_twitch_follow_tells_the_miner(self):
        done = []
        miner = self.twitch(lambda *args: done.append(args))
        job = self.app.run({"site": "twitch", "account": "me", "follow": True, "text": "xqc gone"})
        self.assertEqual([("id-xqc", True)], done)
        self.assertEqual(["gone"], [x["channel"] for x in job["failed"]])
        miner.follows_changed.assert_called_once()

    def test_stops_when_twitch_wants_a_browser(self):
        self.twitch(mock.Mock(side_effect=tw.TwitchError("failed integrity check")))
        job = self.app.run({"site": "twitch", "account": "me", "follow": True, "text": "a1 b1 c1"})
        self.assertEqual((0, []), (job["done"], job["failed"]))
        self.assertIn("integrity", job["stopped"])


class TwitchAnswerTests(unittest.TestCase):
    def test_only_a_clean_answer_counts(self):
        client = tw.TwitchClient("t", "d", "1", "me")
        with mock.patch.object(client, "gql", return_value={"followUser": {"follow": {}, "error": None}}) as gql:
            client.set_follow("5", True)
        gql.assert_called_once_with("FollowButton_FollowUser", {"input": {"targetID": "5", "disableNotifications": True}})
        for answer in ({"unfollowUser": None, "__errors": ["no"]}, {"unfollowUser": None}, {"unfollowUser": {"error": {"code": "X"}}}):
            with mock.patch.object(client, "gql", return_value=answer), self.assertRaises(tw.TwitchError):
                client.set_follow("5", False)


if __name__ == "__main__":
    unittest.main()
