"""Check logins: does every Kick and Twitch account really work? Only looks; nothing is claimed or spent."""
from __future__ import annotations

import copy

from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)
from core.service.twitch import StreakStore, TokenStore
from core.twitch import client as tw
from core.twitch.miner import TwitchMiner

KICK_TESTS = (("login", "Login accepted"), ("watch", "Kick lets it watch"), ("progress", "Drop progress loads"))
TWITCH_TESTS = (("login", "Login accepted"), ("follows", "Followed channels load"), ("watch", "Watch time counts"),
                ("live", "Live connection is up"))
LIVE_WAIT_SECONDS = 30  # a miner that just started needs a moment for its live connection


class CheckFailed(Exception):
    """A test didn't pass; the message is shown to the user."""


class Skipped(Exception):
    """A test that can't be done here; the message says why."""


class ChecksMixin:
    """Part of WinUIBackend: the tests behind Check logins."""

    def check_accounts(self, payload=None):
        """Test every account, or {"only": id}. Each step goes out as a login_check event with the check_id given."""
        payload = payload or {}
        only, check_id = str(payload.get("only") or "").lower(), payload.get("check_id") or ""
        with self._lock:
            kick = [(a["id"], a.get("name") or a["id"]) for a in self.config.accounts if a.get("id")]
        found = [(i, name, "kick", KICK_TESTS, self._check_kick, i) for i, name in kick]
        found += [(f"twitch:{a['login']}", a.get("label") or a.get("name") or a["login"], "twitch", TWITCH_TESTS,
                   self._check_twitch, a["login"]) for a in self._twitch_accounts() if a.get("login")]
        found = [f for f in found if not only or str(f[0]).lower() == only]
        rows = [{"id": i, "name": name, "platform": site,
                 "tests": [{"key": key, "label": label, "state": "wait", "note": ""} for key, label in tests]}
                for i, name, site, tests, _run, _arg in found]
        lock = threading.Lock()

        def tell(done=False):
            self.emit({"type": "login_check", "check_id": check_id, "done": done, "accounts": copy.deepcopy(rows)})

        def test(row, run, arg):
            tests = {t["key"]: t for t in row["tests"]}

            def step(key, work):
                """Runs one test; True when it passed."""
                def show(state, note=""):
                    with lock:
                        tests[key].update(state=state, note=note)
                        tell()
                show("run")
                try:
                    show("ok", work() or "")
                    return True
                except Skipped as why:
                    show("skip", str(why))
                except Exception as exc:
                    show("bad", str(exc) or type(exc).__name__)
                return False

            try:
                run(arg, step)
            except Exception as exc:
                debug_print(f"DEBUG: Login check failed: {exc}")
            with lock:
                for t in row["tests"]:
                    if t["state"] in ("wait", "run"):
                        t.update(state="skip", note="Not tested")
                tell()

        with lock:
            tell()
        threads = [threading.Thread(target=test, args=(row, f[4], f[5]), daemon=True) for row, f in zip(rows, found)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        with lock:
            tell(done=True)
        return {**self.state(), "ok": True, "checks": rows}

    def _check_kick(self, account_id, step):
        def login():
            self._check_accounts(only=account_id)
            status = (self._account_checks.get(account_id) or {}).get("login")
            if status == "expired":
                raise CheckFailed("Kick doesn't accept this login any more. Sign in again on the Accounts page.")
            if status != "ok":
                raise CheckFailed("Kick didn't answer. Try again in a minute.")

        def watch():
            if not kick_viewer.available():
                raise Skipped("Watches with Chrome here, so this can't be tested")
            try:
                kick_viewer.can_watch(account_id)
            except kick_viewer.ViewerError as exc:
                raise CheckFailed(f"This account can't watch right now: {exc}.") from exc

        def progress():
            status, answer = kick_api_request(DROPS_PROGRESS_URL, account_id=account_id, auth=True)
            if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("data"), list):
                raise CheckFailed("Kick didn't give the drop progress. Try again in a minute.")

        if step("login", login):
            step("watch", watch)
            step("progress", progress)

    def _check_twitch(self, login, step):
        miner = self._twitch_miners.get(login)
        # without a running miner (points and drops off) one that never starts does the sign-in part
        account = miner or TwitchMiner(TokenStore(login), self._twitch_settings, lambda *a: None, lambda *a: None,
                                       lambda *a: None, memory=StreakStore(login))
        clients = []

        def sign_in():
            saved = account.signed_in()
            clients.append(tw.TwitchClient(saved["access_token"], saved["device_id"], saved["user_id"], saved["login"]))

        def follows():
            count = len(clients[0].follows())
            return f"{count} channel{'' if count == 1 else 's'}"

        def live():
            if not miner:
                raise Skipped("Twitch points and drops are off")
            deadline = time.monotonic() + LIVE_WAIT_SECONDS
            while not miner.live and miner.state not in ("sign_in", "stopped") and time.monotonic() < deadline:
                time.sleep(0.25)
            if not miner.live:
                raise CheckFailed(miner.error or "No live connection to Twitch. The miner keeps trying; until then "
                                  "points and bonus chests are checked every 5 minutes.")

        if step("login", sign_in):
            step("follows", follows)
            step("watch", clients[0].check_watch_time)
            step("live", live)
