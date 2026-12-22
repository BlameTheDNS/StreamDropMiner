"""Chat mentions: kept over a restart, and a tap opens the channel."""
import os
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.service import notifications, twitch
from core.twitch import client as tw


class Backend(twitch.TwitchMixin, notifications.NotificationsMixin):
    def __init__(self):
        self._lock = threading.RLock()
        self.config = SimpleNamespace(notifications=True, twitch_replies=["Hey!"])
        self.logs, self.events = [], []
        self._twitch_miners = {}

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
        app.logs.clear()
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

    def test_reply_goes_out_once_and_is_kept(self):
        app, said = Backend(), []
        app._twitch_miners["me"] = SimpleNamespace(say=lambda *args: said.append(args))
        mention = app._twitch_mention("mantax", "shroud", "hey @me", "me")
        self.assertTrue(app.twitch_reply({"id": mention, "text": " Not\r\nPRIVMSG  today "})["sent"])
        self.assertEqual([("shroud", "@mantax Not PRIVMSG today")], said)
        self.assertEqual("Not PRIVMSG today", app.twitch_mention({"id": mention})["mention"]["answer"])

    def test_chat_around_it_is_kept(self):
        app = Backend()
        mention, other = app._twitch_mention("mantax", "shroud", "hey @me"), app._twitch_mention("a", "b", "c")
        app._twitch_around(mention, "before", [{"who": "x", "text": "1"}])
        for text in "23":
            app._twitch_around(mention, "after", [{"who": "x", "text": text}])
        found = Backend().twitch_mention({"id": mention})["mention"]
        self.assertEqual((["1"], ["2", "3"]), tuple([line["text"] for line in found[side]] for side in ("before", "after")))
        self.assertNotIn("before", app.twitch_mention({"id": other})["mention"])

    def test_nothing_is_sent_without_text_or_mention(self):
        app = Backend()
        app._twitch_miners["me"] = SimpleNamespace(say=lambda *args: self.fail("sent"))
        mention = app._twitch_mention("mantax", "shroud", "hey @me", "me")
        for payload in ({"id": mention, "text": "  "}, {"id": "nope", "text": "hi"}, None):
            self.assertFalse(app.twitch_reply(payload)["sent"])

    def test_twitchs_reason_is_shown(self):
        app = Backend()
        app._twitch_miners["me"] = SimpleNamespace(say=mock.Mock(side_effect=tw.TwitchError("followers only")))
        mention = app._twitch_mention("mantax", "shroud", "hey @me", "me")
        self.assertEqual({"ok": True, "sent": False, "error": "followers only"}, app.twitch_reply({"id": mention, "text": "hi"}))

    def test_an_older_sign_in_cannot_send(self):
        app = Backend()
        mention = app._twitch_mention("mantax", "shroud", "hey @me", "me")
        for scopes, can in ((None, False), (["chat:read"], False), (["chat:read", "chat:edit"], True)):
            with mock.patch.object(twitch.TokenStore, "load", return_value={"scopes": scopes}):
                self.assertEqual(can, app.twitch_mention({"id": mention})["can_send"])

    def test_the_address_goes_to_every_channel(self):
        app, url = Backend(), "https://www.twitch.tv/shroud"
        with mock.patch.object(notifications.webpush, "devices", return_value=[1]), \
                mock.patch.object(notifications.webpush, "send", return_value=1) as push, \
                mock.patch.object(notifications.notify, "queue") as rest:
            app._notify("t", "hey", event="twitch_mention", platform="twitch", url=url, mention="ab12")
            for _ in range(100):
                if push.called:
                    break
                time.sleep(0.02)
        self.assertEqual(url, app.events[0]["url"])
        self.assertEqual("ab12", app.events[0]["mention"])
        self.assertEqual("./#mention/ab12", push.call_args.kwargs["url"])  # the app opens its reply box
        self.assertEqual(f"hey\n{url}", rest.call_args.args[2])


class ReadyRepliesTests(unittest.TestCase):
    def test_a_new_install_starts_with_some_and_never_shares_them(self):
        from core import config
        first = config._fresh(config.SETTINGS["twitch_replies"][0])
        self.assertIn("Hey!", first)
        first.append("mine")
        self.assertNotIn("mine", config._fresh(config.SETTINGS["twitch_replies"][0]))

    def test_an_emptied_list_stays_empty(self):
        from core import config
        self.assertEqual([], config._replies([]))
        self.assertEqual(["a b"], config._replies([" a \n b", "a b", ""]))


class FakeChat:
    """Twitch chat's side of one connection."""

    def __init__(self, answers):
        self.answers, self.sent = list(answers), []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def settimeout(self, _seconds):
        pass

    def sendall(self, data):
        self.sent.append(data.decode())

    def recv(self, _size):
        return self.answers.pop(0) if self.answers else b""


class SendChatTests(unittest.TestCase):
    WELCOME = b":tmi.twitch.tv 001 me :Welcome, GLHF!\r\n"

    def send(self, *answers, text="hi\r\nQUIT"):
        self.chat = FakeChat(answers)
        with mock.patch.object(tw.socket, "create_connection", return_value=self.chat), \
                mock.patch.object(tw.ssl, "create_default_context") as context:
            context.return_value.wrap_socket.return_value = self.chat
            tw.send_chat("token", "me", "shroud", text)

    def test_sent_as_one_line(self):
        self.send(b":tmi.twitch.tv CAP * ACK :twitch.tv/commands\r\n" + self.WELCOME[:20], self.WELCOME[20:],
                  b":tmi.twitch.tv USERSTATE #shroud\r\n")
        self.assertEqual("PRIVMSG #shroud :hi QUIT\r\n", self.chat.sent[-1])

    def test_a_refusal_says_why(self):
        with self.assertRaisesRegex(tw.TwitchError, "followers-only"):
            self.send(self.WELCOME, b":tmi.twitch.tv NOTICE #shroud :This room is in followers-only mode.\r\n")

    def test_a_bad_sign_in_sends_nothing(self):
        with self.assertRaises(tw.SignInNeeded):
            self.send(b":tmi.twitch.tv NOTICE * :Login authentication failed\r\n")
        self.assertEqual(1, len(self.chat.sent))

    def test_no_answer_is_not_called_sent(self):
        with self.assertRaisesRegex(tw.TwitchError, "didn't confirm"):
            self.send(self.WELCOME)


if __name__ == "__main__":
    unittest.main()
