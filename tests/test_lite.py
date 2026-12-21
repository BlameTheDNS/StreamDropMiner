"""The lite Docker image: no Chrome, and Kick sign-in with a login code."""
import base64
import json
import os
import subprocess
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

from core.service import accounts, queue as queue_service

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def code(cookies):
    return "SDM1:" + base64.b64encode(json.dumps(cookies).encode()).decode()


TOKEN = {"name": "session_token", "value": "1%7Cabc", "domain": ".kick.com", "path": "/", "expiry": 4102444800}


class LoginCodeTests(unittest.TestCase):
    def test_only_kick_cookies(self):
        found = accounts._cookies_from_code(code([
            TOKEN, {"name": "x", "value": "1", "domain": "evilkick.com"}, {"name": "y", "value": "1", "domain": "web.kick.com"},
            {"name": "z", "value": "a\r\nHost: b", "domain": "kick.com"}, "junk"]))
        self.assertEqual([c["name"] for c in found], ["session_token", "y"])

    def test_not_a_code(self):
        for text in (None, "", "hello", "SDM1:%%%", "SDM1:" + base64.b64encode(b"\xff\xfe").decode(), code({"a": 1})):
            self.assertEqual(accounts._cookies_from_code(text), [])


class CopyLoginCodeTests(unittest.TestCase):
    def copy(self, cookies):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "kick.json")
            with open(path, "w", encoding="utf-8") as file:
                json.dump(cookies, file)
            with mock.patch.object(accounts, "cookie_file_for_account", lambda *a: path):
                return accounts.AccountsMixin().copy_login_code({"account_id": "me"})

    def test_the_other_side_reads_it(self):
        result = self.copy([TOKEN, {"name": "cf_clearance", "value": "x", "domain": ".kick.com"}])
        found = accounts._cookies_from_code(result["code"])
        self.assertEqual([(c["name"], c["value"], c["expiry"]) for c in found], [("session_token", "1%7Cabc", 4102444800)])

    def test_expired_or_missing(self):
        for cookies in ([], [{**TOKEN, "expiry": 5}], {"a": 1}):
            self.assertFalse(self.copy(cookies)["ok"])


class LoginWithCodeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "kick.json")
        app = self.app = accounts.AccountsMixin()
        app._lock, app._cookie_status_cache = threading.RLock(), {}
        app._log = lambda *a: None
        app.state = lambda: {}
        app._check_accounts = lambda only=None: None
        app.config = types.SimpleNamespace(accounts=[{"id": "me", "name": "Me", "kick_username": "Viewer"}])
        app.config.set_kick_username = lambda *a: None
        app.config.add_account = lambda name, kick_username=None: app.config.accounts.append({"id": name, "name": name}) or name
        self.answer = (200, {"data": []})
        for patch in (mock.patch.object(accounts, "kick_api_request", lambda *a, **k: self.answer),
                      mock.patch.object(accounts, "fetch_kick_username", lambda token=None: self.username),
                      mock.patch.object(accounts, "cookie_file_for_account", lambda *a: self.path)):
            patch.start()
            self.addCleanup(patch.stop)
        self.username = "viewer"

    def test_signs_in_and_reuses_the_account(self):
        result = self.app.login_with_code({"code": code([TOKEN])})
        self.assertEqual((result["ok"], result["account_id"], len(self.app.config.accounts)), (True, "me", 1))
        with open(self.path, encoding="utf-8") as file:
            self.assertEqual(json.load(file)[0]["value"], "1%7Cabc")
        self.username = "other"
        self.assertEqual(self.app.login_with_code({"code": code([TOKEN])})["account_id"], "other")

    def test_nothing_is_saved_when_refused(self):
        self.answer = (401, {"message": "Unauthenticated."})
        self.assertFalse(self.app.login_with_code({"code": code([TOKEN])})["ok"])
        self.answer = (403, None)  # Cloudflare: can't tell
        self.assertIn("Try again", self.app.login_with_code({"code": code([TOKEN])})["error"])
        self.answer, self.username = (200, {}), "someone"
        self.assertFalse(self.app.login_with_code({"code": code([TOKEN]), "account_id": "me"})["ok"])
        self.assertFalse(os.path.exists(self.path))


class NoChromeTests(unittest.TestCase):
    def test_no_fallback_and_always_light(self):
        app = queue_service.QueueMixin()
        app.config = types.SimpleNamespace(light_mode=False)
        worker = types.SimpleNamespace(light=True)
        with mock.patch.object(queue_service, "chrome_available", lambda: False), \
                mock.patch.object(queue_service.kick_viewer, "available", lambda: True), \
                mock.patch.object(queue_service.kick_viewer, "_account_session", lambda a: ("t", "")):
            self.assertFalse(app._fall_back_to_chrome({"id": "1"}, worker))
            self.assertTrue(app._light_mode_for("https://kick.com/xqc", "me", "1"))

    def test_backend_loads_without_selenium(self):
        script = ("import sys\nfor name in ('selenium', 'undetected_chromedriver'): sys.modules[name] = None\n"
                  "import core.winui_service\nfrom core.browser import chrome_available, make_chrome_driver\n"
                  "assert not chrome_available()\n"
                  "try: make_chrome_driver()\nexcept RuntimeError as exc: print(exc)\n")
        with tempfile.TemporaryDirectory() as data:
            done = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True,
                                  env={**os.environ, "KDM_DATA_DIR": data})
        self.assertIn("no Chrome", done.stdout, done.stderr)


if __name__ == "__main__":
    unittest.main()
