"""Check logins: does every Kick and Twitch account really work? Only looks; nothing is claimed or spent."""
from __future__ import annotations

import copy

from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)
from core import account_settings
from core.service.drop_history import claimed_rewards
from core.service.twitch import StreakStore, TokenStore
from core.twitch import client as tw
from core.twitch.miner import TwitchMiner

KICK_TESTS = (("login", "Login accepted"), ("watch", "Kick lets it watch"), ("progress", "Drop progress loads"))
TWITCH_TESTS = (("login", "Login accepted"), ("follows", "Followed channels load"), ("watch", "Watch time counts"),
                ("live", "Live connection is up"))
# After adding an account the same pop-up shows its data coming in.
KICK_IMPORTS = (("in_profile", "Level and watch streak"), ("in_drops", "Claimed drops"), ("in_cases", "Reward cases"),
                ("in_subs", "Subscriptions"))
TWITCH_IMPORTS = (("in_channels", "Followed channels"), ("in_points", "Channel points"), ("in_drops", "Drop campaigns"),
                  ("in_claimed", "Claimed drops"), ("in_subs", "Subscriptions"))
IMPORT_WAIT_SECONDS = 90  # for all of an account's data together; what isn't in by then comes in later
LIVE_WAIT_SECONDS = 30  # a miner that just started needs a moment for its live connection


class CheckFailed(Exception):
    """A test didn't pass; the message is shown to the user."""


class Skipped(Exception):
    """A test that can't be done here; the message says why."""


class ChecksMixin:
    """Part of WinUIBackend: the tests behind Check logins."""

    def check_accounts(self, payload=None):
        """Test every account, or {"only": id}; {"import": true} also follows its data coming in. Each step goes out as a login_check event with the check_id given."""
        payload = payload or {}
        only, check_id = str(payload.get("only") or "").lower(), payload.get("check_id") or ""
        importing = bool(payload.get("import") and only)
        with self._lock:
            kick = [(a["id"], a.get("name") or a["id"]) for a in self.config.accounts if a.get("id")]
        found = [(i, name, "kick", KICK_TESTS, self._check_kick, i) for i, name in kick]
        found += [(f"twitch:{a['login']}", a.get("label") or a.get("name") or a["login"], "twitch", TWITCH_TESTS,
                   self._check_twitch, a["login"]) for a in self._twitch_accounts() if a.get("login")]
        found = [f for f in found if not only or str(f[0]).lower() == only]
        rows = [{"id": i, "name": name, "platform": site,
                 "tests": [{"key": key, "label": label, "state": "wait", "note": ""} for key, label in tests],
                 "imports": [{"key": key, "label": label, "state": "wait", "note": ""}
                             for key, label in (KICK_IMPORTS if site == "kick" else TWITCH_IMPORTS) if importing]}
                for i, name, site, tests, _run, _arg in found]
        lock = threading.Lock()

        def tell(done=False):
            self.emit({"type": "login_check", "check_id": check_id, "done": done, "accounts": copy.deepcopy(rows)})

        def test(row, run, arg):
            tests = {t["key"]: t for t in row["tests"] + row["imports"]}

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
                if run(arg, step) and importing:
                    (self._import_kick if row["platform"] == "kick" else self._import_twitch)(arg, step)
            except Exception as exc:
                debug_print(f"DEBUG: Login check failed: {exc}")
            with lock:
                for t in tests.values():
                    if t["state"] in ("wait", "run"):
                        t.update(state="skip", note="Not read" if t["key"].startswith("in_") else "Not tested")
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
            return True
        return False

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
            return True
        return False

    # ---- an added account's data coming in ---------------------------------------------------

    @staticmethod
    def _wait_for(ready, deadline):
        """ready() until it gives something; Skipped when that takes too long."""
        while True:
            found = ready()
            if found:
                return found
            if time.monotonic() >= deadline:
                raise Skipped("Still coming in")
            time.sleep(0.25)

    def _import_twitch(self, login, step):
        deadline = time.monotonic() + IMPORT_WAIT_SECONDS

        def part(key):
            def ready():
                miner = self._twitch_miners.get(login)
                if not miner:
                    raise Skipped("Twitch points and drops are off")
                state, note = miner.loaded.get(key) or ("", "")
                if not state and miner.state in ("sign_in", "stopped"):
                    raise CheckFailed(miner.error or "Twitch stopped answering. Check the login again.")
                return (state, note) if state else None

            def work():
                state, note = self._wait_for(ready, deadline)
                if state == "bad":
                    raise CheckFailed(note)
                if state == "skip":
                    raise Skipped(note)
                return note
            return work

        for key in ("channels", "points", "drops", "claimed"):
            step(f"in_{key}", part(key))
        subs = part("subs")
        step("in_subs", lambda: subs() or self._sub_count("twitch", login))

    def _sub_count(self, platform, account):
        account = str(account).lower()
        return str(sum(1 for e in self.subscriptions()["history"]
                       if e["platform"] == platform and str(e["account"]).lower() == account))

    def _import_kick(self, account_id, step):
        deadline = time.monotonic() + IMPORT_WAIT_SECONDS
        name = self._account_name(account_id)

        def profile():
            entry = self._account_checks.get(account_id) or {}
            parts = [f"Level {entry['level']}"] if entry.get("level") is not None else []
            if entry.get("streak") is not None:
                parts.append(f"{entry['streak']} day streak")
            if not parts:
                raise Skipped("Kick doesn't show them now")
            return " \u00b7 ".join(parts)

        def drops():
            status, answer = kick_api_request(DROPS_PROGRESS_URL, account_id=account_id, auth=True)
            if status != 200 or not isinstance(answer, dict) or not isinstance(answer.get("data"), list):
                raise CheckFailed("Kick didn't give your drops. The app tries again by itself.")
            claimed = claimed_rewards(answer["data"])
            self._record_drops(account_id, claimed)
            return str(len(claimed))

        def cases():
            if not account_settings.values(self.config, account_id)["auto_claim_rewards"]:
                raise Skipped("Off")
            # the reward case loop looks at a new account by itself; only wait for it
            self._wait_for(lambda: account_id in self._reward_checked, deadline)
            return f"{len(self._reward_open.get(account_id) or [])} open"

        def subs():
            if self._sync_kick_subs(account_id, name) is None:
                raise CheckFailed("Kick didn't give your subs. The app tries again by itself.")
            return self._sub_count("kick", name)

        step("in_profile", profile)
        step("in_drops", drops)
        step("in_cases", cases)
        step("in_subs", subs)
