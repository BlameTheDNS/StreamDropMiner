"""The Following page: the channels each Kick and Twitch account follows, and following or unfollowing several calmly."""
from __future__ import annotations

import random
import re
import urllib.parse

from core import api
from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)
from core.service.twitch import StreakStore, TokenStore
from core.twitch import client as tw
from core.twitch.miner import TwitchMiner

MAX_CHANGES = 50  # channels per go: the sites can block an account that does too many
PAUSE_SECONDS = (3.0, 5.0)  # between two channels
LIST_SECONDS = 300  # a loaded list is shown again this long
LAST_LIVE_SECONDS = 6 * 3600  # Kick's last stream of a channel takes a request per channel
FAILS_IN_A_ROW = 3  # then something is wrong for all of them
KICK_FOLLOWED = "https://kick.com/api/v2/channels/followed-page"
KICK_FOLLOW = "https://kick.com/api/v2/channels/{}/follow"
KICK_VIDEOS = "https://kick.com/api/v2/channels/{}/videos"
SITES = {"kick": "Kick", "twitch": "Twitch"}
NAMES = {"kick": re.compile(r"[a-z0-9_-]{1,50}"), "twitch": re.compile(r"[a-z0-9_]{2,25}")}


class Refused(Exception):
    """The site doesn't want more of this now: stop."""


class NotDone(Exception):
    """This one channel didn't work; the next may."""


def parse_channels(text, site):
    """(names, things that aren't a channel on this site) from pasted names and links."""
    names, wrong = [], []
    for part in re.split(r"[\s,;]+", str(text or "").strip()):
        if not part:
            continue
        link = re.match(r"(?:https?://)?(?:www\.|m\.)?(kick\.com|twitch\.tv)/([^/?#]+)", part, re.I)
        name = (link.group(2) if link else part.lstrip("@")).lower()
        if (link and not link.group(1).lower().startswith(site)) or not NAMES[site].fullmatch(name):
            wrong.append(part[:60])
        elif name not in names:
            names.append(name)
    return names, wrong


def _iso(text):
    """Kick's "2026-12-22 00:05:21" (UTC) as an ISO time."""
    text = str(text or "").strip().replace(" ", "T")
    return text if not text or text.endswith("Z") or "+" in text else text + "Z"


def kick_followed(account_id):
    """Every channel a Kick account follows. Raises Refused with the reason."""
    rows, cursor, seen = [], None, set()
    for _ in range(100):
        status, page = api.kick_api_request(KICK_FOLLOWED + (f"?cursor={urllib.parse.quote(str(cursor))}" if cursor else ""),
                                            account_id=account_id, auth=True)
        if status == 401:
            raise Refused("Sign in to this Kick account again, on the Accounts page.")
        if status != 200 or not isinstance(page, dict) or not isinstance(page.get("channels"), list):
            raise Refused("Kick didn't give the followed channels. Try again in a minute.")
        for c in page["channels"]:
            slug = str((c or {}).get("channel_slug") or "").lower()
            if slug and slug not in {row["slug"] for row in rows}:
                rows.append({"slug": slug, "name": c.get("user_username") or slug, "image": c.get("profile_picture") or "",
                             "live": bool(c.get("is_live")), "viewers": c.get("viewer_count") if c.get("is_live") else None,
                             "game": (c.get("category_name") or "") if c.get("is_live") else "", "last_live": None})
        cursor = page.get("nextCursor")
        if not cursor or cursor in seen:
            break
        seen.add(cursor)
    return rows


def kick_last_live(slug):
    """When the newest stream Kick still lists of a channel started; "" when it lists none, None without an answer."""
    status, videos = api.kick_api_request(KICK_VIDEOS.format(urllib.parse.quote(slug)))
    if status != 200 or not isinstance(videos, list):
        return "" if status == 404 else None
    return max((_iso(v.get("created_at")) for v in videos if isinstance(v, dict)), default="")


def kick_unfollow(account_id, slug):
    """Following has no counterpart here: Kick wants that done in the browser, so the page links there instead."""
    status, _ = api.kick_api_request(KICK_FOLLOW.format(urllib.parse.quote(slug)), "DELETE", account_id=account_id, auth=True)
    if status in (200, 201, 202, 204):
        return
    if status == 401:
        raise Refused("Kick wants you to sign in again, on the Accounts page.")
    if status in (403, 429):
        raise Refused(f"Kick doesn't accept this from the app right now ({status}). Do it on kick.com, or try again later.")
    if status == 404:
        raise NotDone("this channel doesn't exist on Kick")
    raise NotDone(f"Kick answered {status}" if status else "Kick gave no answer")


class FollowingMixin:
    """Part of WinUIBackend: the commands behind the Following page."""

    # ---- the accounts ------------------------------------------------------------------------

    def _following_accounts(self, site):
        if site == "kick":
            with self._lock:
                return [{"id": a["id"], "name": a.get("name") or a["id"]} for a in self.config.accounts if a.get("id")]
        return [{"id": a["login"], "name": a.get("label") or a.get("name") or a["login"]}
                for a in self._twitch_accounts() if a.get("login")]

    def _following_twitch(self, login):
        """call(name, *args): a TwitchClient method for this account, with its sign-in renewed when needed."""
        miner = self._twitch_miners.get(login)
        account = miner or TwitchMiner(TokenStore(login), self._twitch_settings, lambda *a: None, lambda *a: None,
                                       lambda *a: None, memory=StreakStore(login))
        made = []

        def client():
            if miner and miner.client:
                return miner.client
            if not made:
                saved = account.signed_in()
                made.append(tw.TwitchClient(saved["access_token"], saved["device_id"], saved["user_id"], saved["login"]))
            return made[0]

        def call(name, *args):
            try:
                return getattr(client(), name)(*args)
            except tw.SignInNeeded:
                fresh = account._refresh()
                client().token = fresh["access_token"]
                return getattr(client(), name)(*args)
        return call

    # ---- the list ----------------------------------------------------------------------------

    def following(self, payload=None):
        """{site, account, refresh}: the followed channels, the site's accounts and what is being changed now."""
        payload = payload or {}
        site = payload.get("site") if payload.get("site") in SITES else "kick"
        accounts = self._following_accounts(site)
        account = str(payload.get("account") or "")
        if account not in [a["id"] for a in accounts]:
            account = accounts[0]["id"] if accounts else ""
        answer = {"ok": True, "site": site, "account": account, "accounts": accounts, "channels": [], "problem": "",
                  "max": MAX_CHANGES, "job": self._following_job(site)}
        if not account:
            return answer
        lists = self.__dict__.setdefault("_following_lists", {})
        kept = lists.get((site, account))
        if payload.get("refresh") or not kept or time.monotonic() - kept[0] > LIST_SECONDS:
            try:
                rows = kick_followed(account) if site == "kick" else self._following_twitch_rows(account)
            except (Refused, tw.TwitchError) as exc:
                return {**answer, "problem": str(exc)}
            kept = lists[(site, account)] = (time.monotonic(), rows)
            if site == "kick":
                threading.Thread(target=self._following_last_live, args=(account, rows), name="kick-last-live", daemon=True).start()
        if site == "twitch":
            miner = self._twitch_miners.get(account)
            points = {c.login: c.balance for c in list(miner.channels.values())} if miner else {}
            favourites = set(getattr(self.config, "twitch_favourites", []) or [])
            answer["channels"] = [{**row, "points": points.get(row["slug"]), "favourite": row["slug"] in favourites} for row in kept[1]]
        else:
            answer["channels"] = [dict(row) for row in kept[1]]
        return answer

    def _following_twitch_rows(self, login):
        call = self._following_twitch(login)
        follows = call("follows")
        try:
            details = call("channel_details", [f["login"] for f in follows])
        except tw.TwitchError:
            details = {}  # the list is still useful without who is live
        blank = {"image": "", "live": False, "viewers": None, "game": "", "last_live": ""}
        return [{**blank, **details.get(f["login"], {}), "id": f["id"], "slug": f["login"], "name": f["name"]} for f in follows]

    def _following_last_live(self, account, rows):
        """Fill in when Kick's offline channels last streamed, one by one, and tell the page."""
        known = self.__dict__.setdefault("_kick_last_live", {})  # slug -> (monotonic time, ISO time or "")
        asked = 0
        for row in rows:
            if row["live"]:
                continue
            found = known.get(row["slug"])
            if not found or time.monotonic() - found[0] > LAST_LIVE_SECONDS:
                if getattr(self, "_shutting_down", False):
                    return
                when = kick_last_live(row["slug"])
                if when is None:
                    continue
                found = known[row["slug"]] = (time.monotonic(), when)
                asked += 1
                time.sleep(0.3)
            row["last_live"] = found[1]
            if asked and asked % 25 == 0:
                self.emit({"type": "following", "site": "kick", "account": account})
        self.emit({"type": "following", "site": "kick", "account": account})

    # ---- following and unfollowing -------------------------------------------------------------

    def _following_job(self, site):
        job = self.__dict__.get("_following_jobs", {}).get(site)
        return {k: v for k, v in job.items() if k != "stop"} if job else None

    def following_change(self, payload=None):
        """{site, account, follow, channels: [name] or text}: start doing them one by one in the background.
        Following on Kick isn't done here: "open" in the answer are the channels to follow on kick.com."""
        payload = payload or {}
        site, follow = payload.get("site"), bool(payload.get("follow"))
        if site not in SITES or str(payload.get("account") or "") not in [a["id"] for a in self._following_accounts(site)]:
            return {"ok": False, "error": "Pick an account first."}
        account = str(payload["account"])
        given = payload.get("channels")
        names, wrong = parse_channels(" ".join(map(str, given)) if isinstance(given, list) else payload.get("text"), site)
        if wrong:
            return {"ok": True, "started": False, "problem": f"Not a channel on {SITES[site]}: {', '.join(wrong[:5])}"}
        rows = self.__dict__.get("_following_lists", {}).get((site, account), (0, []))[1]
        if follow:
            already = {row["slug"] for row in rows}
            left = [n for n in names if n not in already]
            if names and not left:
                return {"ok": True, "started": False, "problem": "You already follow " + ("that channel." if len(names) == 1 else "those channels.")}
            names = left
        if not names:
            return {"ok": True, "started": False, "problem": "Type a channel name or paste a link first."}
        if len(names) > MAX_CHANGES:
            return {"ok": True, "started": False, "problem": f"At most {MAX_CHANGES} channels per go, this is {len(names)}."}
        if site == "kick" and follow:
            return {"ok": True, "started": False, "open": names}  # you press Follow on Kick itself
        with self._lock:
            jobs = self.__dict__.setdefault("_following_jobs", {})
            if jobs.get(site) and not jobs[site]["finished"]:
                return {"ok": True, "started": False, "problem": f"{SITES[site]} is still busy with the last ones."}
            job = jobs[site] = {"site": site, "account": account, "follow": follow, "total": len(names), "done": 0,
                                "current": names[0], "failed": [], "stopped": "", "finished": False, "stop": threading.Event()}
        threading.Thread(target=self._following_run, args=(job, names), name=f"following-{site}", daemon=True).start()
        return {"ok": True, "started": True, "job": self._following_job(site)}

    def following_stop(self, payload=None):
        job = self.__dict__.get("_following_jobs", {}).get((payload or {}).get("site"))
        if job and not job["finished"]:
            job["stop"].set()
        return {"ok": True}

    def _following_run(self, job, names):
        site, account, follow = job["site"], job["account"], job["follow"]
        verb = "Followed" if follow else "Unfollowed"
        in_a_row, changed = 0, []

        def tell():
            self.emit({"type": "following_job", "job": {k: v for k, v in job.items() if k != "stop"}})
        try:
            change = self._following_changer(site, account, names, follow)
            for n, name in enumerate(names):
                if n and job["stop"].wait(random.uniform(*PAUSE_SECONDS)) or getattr(self, "_shutting_down", False):
                    job["stopped"] = "You stopped it."
                    break
                job["current"] = name
                tell()
                try:
                    change(name)
                    changed.append(name)
                    job["done"] += 1
                    in_a_row = 0
                    self._log(f"{verb} {name}", "Following", name, platform=site)
                except NotDone as exc:
                    job["failed"].append({"channel": name, "error": str(exc)})
                    in_a_row += 1
                    self._log(f"Couldn't {'follow' if follow else 'unfollow'} {name}: {exc}", "Following", name, platform=site)
                    if in_a_row >= FAILS_IN_A_ROW and n + 1 < len(names):
                        raise Refused(f"{FAILS_IN_A_ROW} in a row didn't work. Try again later.") from exc
        except (Refused, tw.SignInNeeded) as exc:
            job["stopped"] = str(exc)
        except Exception as exc:
            job["stopped"] = f"{SITES[site]} can't be reached: {exc}"
        finally:
            if job["stopped"]:
                self._log(f"Stopped after {job['done']} of {job['total']}: {job['stopped']}", "Following", platform=site)
            if changed:
                self.__dict__.setdefault("_following_lists", {}).pop((site, account), None)
                miner = self._twitch_miners.get(account) if site == "twitch" else None
                if miner:
                    miner.follows_changed()
            job["finished"], job["current"] = True, ""
            tell()

    def _following_changer(self, site, account, names, follow):
        """change(name) for this account; raises NotDone or Refused."""
        if site == "kick":
            return lambda name: kick_unfollow(account, name)
        call = self._following_twitch(account)
        found = call("channel_details", names)

        def change(name):
            if name not in found:
                raise NotDone("this channel doesn't exist on Twitch")
            try:
                call("set_follow", found[name]["id"], follow)
            except tw.SignInNeeded:
                raise
            except tw.TwitchError as exc:
                text = str(exc).lower()
                if any(word in text for word in ("integrity", "429", "403", "rate", "limit", "forbidden", "unauth")):
                    raise Refused(f"Twitch doesn't allow this right now ({exc}). Try again later.") from exc
                raise NotDone(str(exc)) from exc
        return change
