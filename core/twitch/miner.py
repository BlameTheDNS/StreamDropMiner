"""Twitch channel points for one account, on every followed channel.

- Twitch's Hermes websocket says when channels go live, when points come in, when a bonus chest can be
  claimed, and about raids and moments, for every followed channel at once.
- Watch time only counts on two channels at a time per account. Those two get a "minute watched" every
  20 seconds after a real playlist and segment request (Twitch ignores watch time without them since 2025).
  Channels whose watch streak is still open this stream come first, then favourites, channels where a sub
  gives a points bonus, and the ones with the most points.
- With chat on, the account sits in the chat of every live followed channel without typing.
"""
from __future__ import annotations

import collections
import functools
import json
import re
import random
import secrets
import socket
import ssl
import threading
import time
from datetime import datetime, timezone

from core.twitch import client as tw
from core.twitch.importer import _iso_utc
from core.twitch.ws import Closed, WebSocket

WATCH_SECONDS = 20  # one round: each watched channel gets a minute-watched once per round
SLOTS = 2  # Twitch counts watch time on two channels per account at a time
STREAK_SECONDS = 7 * 60  # a watch streak is in after a few minutes of a stream
TOPICS_PER_SOCKET = 50
NOT_COUNTING_SECONDS = 20 * 60  # watched this long without a single point: say so
SUBSCRIBE_RETRIES = 5  # Twitch refused a topic: ask again this many times
POINTS_CHECK_SECONDS = 5 * 60  # ask the watched channels' balance and bonus chest too, next to the live messages
HERMES_URL = f"wss://hermes.twitch.tv/v1?clientId={tw.CLIENT_ID_WEB}"
MIN_BET = 10  # Twitch's smallest prediction
STREAK_BREAK_SECONDS = 30 * 60  # a stream only counts for the streak this long after the last one ended
DROPS_SYNC_SECONDS = 15 * 60
DROP_GAMES_SECONDS = 30 * 60  # how long the list of games with drops streams live is kept
CLAIM_RETRY_SECONDS = 2 * 60  # a fully watched drop that isn't claimed yet: check the inventory this often
DROP_TARGET_SECONDS = 2 * 60  # look again for the best drop channel this often
DROP_STUCK_SECONDS = 15 * 60  # watching for a drop this long without progress: try another channel


class Reconnect(Exception):
    """Twitch asks to move the live connection to another address."""

    def __init__(self, url):
        super().__init__("reconnect")
        self.url = url


def _now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def box_art(url):
    """Twitch box art comes with {width}x{height} placeholders; history wants a real picture."""
    return (url or "").replace("{width}", "144").replace("{height}", "192")


def open_drops(campaign, now=None):
    """Drops of a campaign that can still be earned by watching (a fully watched one only waits for its claim)."""
    now = now or _now_iso()
    return [d for d in campaign.get("drops") or [] if not d["claimed"] and not d["subs"] and d["required"] > 0
            and int(d.get("current") or 0) < d["required"]
            and (d["starts_at"] or "")[:19] <= now and (not d["ends_at"] or d["ends_at"][:19] > now)]


def drops_mode(settings):
    """What matters most, as set under Settings > Drops:
    off       no drops
    followed  Points: only added campaigns take a watch slot; others run when that costs no points
    auto      Both: added campaigns and your games on any channel, others on channels you follow
    all       Drops: every campaign, on any channel
    games     Only my games: campaigns of your games, on any channel, and nothing else"""
    if not settings.get("twitch_drops", True):
        return "off"
    if settings.get("twitch_drops_games_only", False):
        return "games"
    if settings.get("twitch_drops_all", False):
        return "all"
    return "followed" if settings.get("twitch_drops_followed_only", False) else "auto"


def cares_about(campaign, settings):
    """A campaign you asked for: added, in your priority order, or a game on your auto-add list."""
    games = [str(g).lower() for g in settings.get("auto_add_games") or []]
    picked = {str(i) for i in (settings.get("twitch_added_drops") or []) + (settings.get("twitch_drop_order") or [])}
    if drops_mode(settings) == "games":
        return (campaign.get("game") or "").lower() in games
    return campaign["id"] in picked or (campaign.get("game") or "").lower() in games or drops_mode(settings) == "all"


def wanted_campaigns(campaigns, settings, now=None):
    """Campaigns to farm, most wanted first: your own order (the arrows on the Dashboard), then campaigns you
    added, then games on the auto-add list in that order, then ending soonest.
    Each comes with whether it may be watched on channels you don't follow."""
    games = [str(g).lower() for g in settings.get("auto_add_games") or []]
    added = [str(i) for i in settings.get("twitch_added_drops") or []]
    order = [str(i) for i in settings.get("twitch_drop_order") or []]
    mode = drops_mode(settings)
    big = 10 ** 6
    out = []
    for c in campaigns.values():
        # an unlinked campaign only when you added it: it watches now and is claimed once you link
        if not open_drops(c, now) or (not c.get("connected") and c["id"] not in added):
            continue
        game = (c.get("game") or "").lower()
        if mode == "games" and game not in games:
            continue
        key = (order.index(c["id"]) if c["id"] in order else big,
               added.index(c["id"]) if c["id"] in added else big,
               games.index(game) if game in games else big)
        # an added campaign may always use any channel; games on the auto list too unless you chose followed only
        anywhere = c["id"] in added or mode in ("all", "games") or (mode == "auto" and game in games)
        out.append((key, c.get("ends_at") or "9999", c["id"], c, anywhere))
    out.sort(key=lambda item: item[:3])
    return [(c, anywhere) for *_, c, anywhere in out]


REGION_RETRY_SECONDS = 7 * 24 * 3600  # Twitch refused a bet for the country: try again after this


def choose_bet(event, balance, bet):
    """(outcome, points) for a prediction, with the old miner's strategies, or None to skip.

    event: Twitch's prediction event (outcomes with total_users, total_points, top_predictors).
    bet: the twitch_bet settings.
    """
    outcomes = [o for o in event.get("outcomes") or [] if o.get("id")]
    if len(outcomes) < 2 or not balance or balance < int(bet.get("minimum_points") or 0):
        return None
    users = sum(int(o.get("total_users") or 0) for o in outcomes)
    points = sum(int(o.get("total_points") or 0) for o in outcomes)

    def share_users(o):
        return 100 * int(o.get("total_users") or 0) / users if users else 0

    def odds(o):
        own = int(o.get("total_points") or 0)
        return points / own if own else 0

    def top_points(o):
        return max([int(p.get("points") or 0) for p in o.get("top_predictors") or []] or [0])

    strategy = str(bet.get("strategy") or "SMART").upper()
    if strategy == "MOST_VOTED":
        outcome = max(outcomes, key=share_users)
    elif strategy == "HIGH_ODDS":
        outcome = max(outcomes, key=odds)
    elif strategy == "PERCENTAGE":
        outcome = max(outcomes, key=lambda o: int(o.get("total_points") or 0))
    elif strategy == "SMART_MONEY":
        outcome = max(outcomes, key=top_points)
    elif strategy.startswith("NUMBER_"):
        index = int(strategy.split("_", 1)[1] or 1) - 1
        outcome = outcomes[index] if index < len(outcomes) else outcomes[0]
    else:  # SMART: close call -> best odds, clear favourite -> most voted
        gap = abs(share_users(outcomes[0]) - share_users(outcomes[1]))
        limit = bet.get("percentage_gap")
        outcome = max(outcomes, key=odds) if gap < (20 if limit is None else int(limit)) else max(outcomes, key=share_users)
    # "only bet when": the whole prediction for the totals, the chosen side for the rest
    measure = {
        "TOTAL_USERS": lambda: users, "TOTAL_POINTS": lambda: points,
        "DECISION_USERS": lambda: int(outcome.get("total_users") or 0),
        "DECISION_POINTS": lambda: int(outcome.get("total_points") or 0),
        "PERCENTAGE_USERS": lambda: share_users(outcome), "ODDS": lambda: odds(outcome),
        "ODDS_PERCENTAGE": lambda: 100 / odds(outcome) if odds(outcome) else 0, "TOP_POINTS": lambda: top_points(outcome),
    }.get(str(bet.get("filter_by") or "NONE").upper())
    if measure:
        found, wanted = measure(), float(bet.get("filter_value") or 0)
        if not {"GT": found > wanted, "LT": found < wanted, "LTE": found <= wanted}.get(
                str(bet.get("filter_where") or "GTE").upper(), found >= wanted):
            return None
    amount = min(int(balance * int(bet.get("percentage") or 5) / 100), int(bet.get("max_points") or 50000))
    if bet.get("stealth_mode"):
        if amount >= top_points(outcome):
            amount = top_points(outcome) - random.randint(1, 5)  # just under the top bet on that side
    if amount < MIN_BET:
        return None
    return outcome, amount


def bet_delay(event, bet):
    """Seconds after the prediction opened at which to bet."""
    window = float(event.get("prediction_window_seconds") or 0)
    delay = float(bet.get("delay") or 0)
    mode = str(bet.get("delay_mode") or "FROM_END").upper()
    if mode == "FROM_START":
        return min(delay, window)
    if mode == "PERCENTAGE":
        return window * max(min(delay, 1), 0)
    return max(window - delay, 0)


def short(points):
    points = int(points or 0)
    if points >= 1_000_000:
        return f"{points / 1_000_000:.2f}M"
    if points >= 10_000:
        return f"{points / 1000:.1f}k"
    return f"{points:,}"


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _rid():
    return secrets.token_urlsafe(16)[:21]


CHAT_LINE = re.compile(r"(?:@(\S+) )?:([^!\s]+)!\S+ PRIVMSG #(\S+) :(.*)", re.S)
CHAT_AROUND = 5  # chat messages kept before and after a mention
CHAT_AROUND_SECONDS = 1800  # and no older or later than this
CHAT_REMOVED = re.compile(r"(?:@(\S+) )?:\S+ CLEARCHAT #(\S+) :(\S+)")


@functools.lru_cache(maxsize=64)
def _word_pattern(words):
    return re.compile("|".join(rf"(?<!\w){re.escape(w)}(?!\w)" for w in words), re.I) if words else None


def find_word(text, words):
    """The first of these whole words (or phrases) in the text, or ""."""
    pattern = _word_pattern(tuple(words))
    found = pattern.search(text) if pattern else None
    return found.group(0) if found else ""


class Channel:
    def __init__(self, cid, login, name):
        self.id, self.login, self.name = cid, login, name
        self.balance = None
        self.points_enabled = True
        self.bonus = 0.0  # extra points per minute from a sub (0.2 = 20%)
        self.online = False
        self.offline_at = None  # monotonic time its last stream ended, when seen
        self.broadcast_id = ""
        self.game = self.game_id = ""
        self.info_at = 0.0
        self.watched = 0  # seconds watched this stream
        self.streak_done = False
        self.playlist = ""
        self.playlist_at = 0.0
        self.seen = []
        self.fails = 0  # watch rounds in a row that failed
        self.unpaid = 0  # seconds watched since its points last went up

    def went_live(self, broadcast_id=""):
        if broadcast_id and broadcast_id != self.broadcast_id:
            self.watched, self.streak_done = 0, False
        self.online = True
        self.broadcast_id = broadcast_id or self.broadcast_id

    def went_offline(self):
        if self.online:
            self.offline_at = time.monotonic()
        self.online = False
        self.playlist, self.info_at = "", 0.0


class TwitchMiner:
    """Runs in its own threads until stop(). Everything it finds goes out through the callbacks."""

    def __init__(self, store, settings, on_log, on_points, on_subs, on_status=None, on_drops=None, on_claimed=None,
                 on_watch=None, on_manual=None, memory=None, on_notify=None, on_mention=None, on_around=None, on_import=None,
                 on_past_subs=None):
        """store: load() -> {access_token, refresh_token, device_id, user_id, login}, save(dict).
        settings: () -> dict of the twitch_* switches. on_log(message, channel). on_points(login, channel,
        balance, reason, event). on_subs(subs, first_sync). on_status()."""
        self.store, self.settings = store, settings
        self.on_notify = on_notify or (lambda event, title, message, url="", mention="", critical=False: None)
        self.on_mention = on_mention or (lambda who, channel, text, kind="": "")  # returns the id it is kept under
        self.on_around = on_around or (lambda mention, side, lines: None)  # chat "before" or "after" a kept mention
        self._chat_recent = {}  # channel -> its last few messages
        self._chat_waiting = []  # mentions still collecting what is said after them: [id, channel, messages left, until]
        self.region_locked = 0.0  # when Twitch last refused a bet because of the country; 0 = it didn't
        self._bet_lock = threading.Lock()  # one bet at a time: a refusal for the country stops the ones waiting
        self._follows_at = float("inf")  # when the followed channels are loaded again
        self._told = {}  # (kind, channel, ...) -> when a chat line like that was last told
        self._chat_words = (None, (), ())  # (read at, words, danger words)
        self.memory = memory  # load()/save(dict): which streaks are done, so a restart doesn't start over
        self._remembered, self._remembered_at = {}, 0.0
        self.on_log, self.on_points, self.on_subs = on_log, on_points, on_subs
        self.on_status = on_status or (lambda: None)
        self.on_drops = on_drops or (lambda snapshot: None)  # campaigns and progress, for the pages
        self.on_claimed = on_claimed or (lambda entries, quiet: None)  # drop history entries
        self.on_import = on_import or (lambda state, found=0, added=0: None)  # reading your claimed drops from Twitch
        self.on_past_subs = on_past_subs or (lambda bought, ended: 0)  # subs from before the app; returns how many were new
        self._past_subs_tries = 0
        self.loaded = {}  # what came in since the start: part -> (ok, bad or skip, note), for the pop-up after signing in
        self.on_watch = on_watch or (lambda channel, text: None)  # started watching a channel for a drop
        self.campaigns = {}  # id -> parse_campaign dict with progress
        self.drop_target = None  # (Channel, campaign id) being watched for a drop
        self._extra = {}  # channel id -> Channel watched for drops but not followed
        self._manual = {}  # channel login -> Channel added with Add link on the Dashboard
        self.on_manual = on_manual  # (channel login, seconds watched): time on an Add link channel
        self._skip_until = {}  # channel id -> monotonic time: no drop progress there, leave it alone
        self._drop_watch = {"channel": "", "since": 0.0, "progress_at": 0.0}
        self._drops_at = self._target_at = 0.0
        self.searching = False  # Start queue pressed: looking for the drop channel
        self._said = set()
        self._claim_said = {}  # drop id -> last thing logged about its claim
        self._history_seen = None  # Twitch's claimed drops as last handed to the drop history
        self._drops_synced = ""
        self._drops_error = ""
        self._drops_summary = ""
        self._drop_games, self._drop_games_at = {}, 0.0
        self._stop = threading.Event()
        self._lock = threading.RLock()
        self.channels = {}  # id -> Channel
        self.state, self.error = "starting", ""
        self.watching = []
        self.client = None
        self._topics_version = 0
        self.blocked = ""  # why watch time can't reach Twitch from this network, for the log and the pages
        self._live = None  # the live connection for your points: True, False (said so in the log) or None
        self._points_checked_at = time.monotonic()
        self._sockets = []
        self._raids = set()
        self._predictions = {}  # event id -> {"event", "timer", "placed", "channel"}
        self._gift_sync_at = 0.0
        self._thread = None
        self._gen = 0  # each (re)start; threads of an older one end

    # ---- life ----------------------------------------------------------------------------

    @property
    def login(self):
        return (self.store.load() or {}).get("login", "")

    def start(self):
        settings = self.settings()
        # like Start queue: the page shows "Starting…" until the first drop channel is chosen
        self.searching = bool(settings.get("twitch_drops", True)) and not settings.get("twitch_drops_paused", False)
        self._thread = threading.Thread(target=self._run, name=f"twitch-{self.login}", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        for ws in list(self._sockets):
            ws.close()
        self._set_state("stopped")

    @property
    def live(self):
        """True while the live connection for this account's points is up."""
        return self._live is True

    @property
    def stopped(self):
        return self._stop.is_set()

    def status(self):
        with self._lock:
            online = [c for c in self.channels.values() if c.online]
            return {"login": self.login, "state": self.state, "error": self.error, "channels": len(self.channels),
                    "online": len(online), "watching": [c.name for c in self.watching]}

    def _set_state(self, state, error=""):
        if (state, error) != (self.state, self.error):
            self.state, self.error = state, error
            try:
                self.on_status()
            except Exception:
                pass

    def _log(self, message, channel=None):
        try:
            self.on_log(message, channel.name if isinstance(channel, Channel) else (channel or ""))
        except Exception:
            pass

    def _alive(self, gen):
        return not self._stop.is_set() and self._gen == gen and self.state == "running"

    def _sleep(self, seconds):
        return self._stop.wait(max(0.0, seconds))

    def _run(self):
        delay = 30
        while not self._stop.is_set():
            try:
                self._setup()
                delay = 30
                self._housekeeping()
                if self.state == "sign_in":
                    return
            except tw.SignInNeeded as exc:
                self._set_state("sign_in", str(exc))
                self._log(f"[{self.login}] {exc}")
                return
            except Exception as exc:  # Twitch down, no internet: try again later
                self._set_state("error", str(exc))
                self._log(f"[{self.login}] Twitch points paused: {exc}. Trying again in {delay // 60 or 1} min.")
                if self._sleep(delay):
                    return
                delay = min(delay * 2, 15 * 60)

    # ---- tokens --------------------------------------------------------------------------

    def _refresh(self):
        """A new access token from the refresh token; raises SignInNeeded when that fails too."""
        saved = dict(self.store.load() or {})
        if not saved.get("refresh_token"):
            raise tw.SignInNeeded("Twitch sign-in expired. Sign in again.")
        fresh = tw.refresh_token(saved["device_id"], saved["refresh_token"])
        saved["access_token"] = fresh["access_token"]
        saved["refresh_token"] = fresh.get("refresh_token") or saved["refresh_token"]
        self.store.save(saved)
        if self.client:
            self.client.token = saved["access_token"]
        return saved

    def _call(self, fn, *args):
        try:
            return fn(*args)
        except tw.SignInNeeded:
            self._refresh()
            return fn(*args)

    # ---- setup and the slow loop -----------------------------------------------------------

    def signed_in(self):
        """The saved sign-in, checked with Twitch and renewed when needed. Raises SignInNeeded."""
        saved = self.store.load() or {}
        token = saved.get("access_token")
        if not token:
            raise tw.SignInNeeded("Not signed in to Twitch.")
        try:
            who = tw.validate(token)
        except tw.SignInNeeded:
            newer = self.store.load() or {}  # another thread may have renewed it just now
            saved = newer if newer.get("access_token") not in (None, "", token) else self._refresh()
            who = tw.validate(saved["access_token"])
        if who["login"] and (who["login"] != saved.get("login") or who["user_id"] != saved.get("user_id")):
            saved.update(who)
            self.store.save(saved)
        return saved

    def _setup(self):
        saved = self.signed_in()
        self.client = tw.TwitchClient(saved["access_token"], saved["device_id"], saved["user_id"], saved["login"])
        self._load_channels(first=True)
        self._gen += 1
        gen = self._gen
        self._set_state("running")
        threading.Thread(target=self._watch_loop, args=(gen,), name=f"twitch-watch-{self.login}", daemon=True).start()
        threading.Thread(target=self._chat_loop, args=(gen,), name=f"twitch-chat-{self.login}", daemon=True).start()
        threading.Thread(target=self._socket_manager, args=(gen,), name=f"twitch-ws-{self.login}", daemon=True).start()

    def follows_changed(self):
        """You followed or unfollowed channels in the app: load the list again now."""
        self._follows_at = 0.0

    def _load_channels(self, first=False):
        follows = self._call(self.client.follows)
        with self._lock:
            known = self.channels
            fresh = {}
            for f in follows:
                fresh[f["id"]] = known.get(f["id"]) or Channel(f["id"], f["login"], f["name"])
            added = [c for cid, c in fresh.items() if cid not in known]
            changed = set(fresh) != set(known)
            self.channels = fresh
        if added:
            contexts = self._call(self.client.points_contexts, [c.login for c in added])
            for c in added:
                ctx = contexts.get(c.login) or {}
                c.balance = ctx.get("balance")
                c.points_enabled = ctx.get("points_enabled", True)
                c.bonus = ctx.get("bonus") or 0.0
                if c.balance is not None:
                    self.on_points(self.login, c.login, c.balance, "Watch", None)
                if ctx.get("claim_id"):
                    self._claim_bonus(c, ctx["claim_id"])
        with self._lock:
            balances = [c.balance for c in self.channels.values() if c.balance is not None]
        self.loaded["channels"] = ("ok", str(len(follows)))
        self.loaded["points"] = ("ok", f"{short(sum(balances))} in {len(balances)} channel{'' if len(balances) == 1 else 's'}")
        if first:
            self._recall_streaks()
        else:
            self._refresh_bonuses({c.id for c in added})
        live = self._call(self.client.live_streams, list(self.channels))
        with self._lock:
            for cid, c in self.channels.items():
                if cid in live:
                    c.went_live(live[cid])
                elif c.online:
                    c.went_offline()
        if first:
            online = sum(1 for c in self.channels.values() if c.online)
            self._log(f"[{self.login}] Loaded {len(self.channels)} followed channels, {online} live now.")
        elif added:
            self._log(f"[{self.login}] Now following {', '.join(c.name for c in added)}.")
        if changed and not first:
            self._topics_version += 1  # the sockets subscribe again with the new list

    def _refresh_bonuses(self, known):
        """A sub that started or ended, and a bonus chest the live connection missed (once an hour)."""
        with self._lock:
            live = [c for c in self.channels.values() if c.online and c.id not in known]
        try:
            contexts = self._call(self.client.points_contexts, [c.login for c in live]) if live else {}
        except tw.SignInNeeded:
            raise
        except Exception:
            return
        for c in live:
            ctx = contexts.get(c.login)
            if ctx:
                c.bonus = ctx.get("bonus") or 0.0
                if ctx.get("claim_id"):
                    self._claim_bonus(c, ctx["claim_id"])

    # ---- streaks across restarts ---------------------------------------------------------

    def _recall_streaks(self):
        """What was watched of each stream before the restart. A new stream starts at zero by itself."""
        saved = self.memory.load() if self.memory else {}
        self._remembered = dict(saved or {})  # what is on disk now
        self.region_locked = float((saved or {}).get("region_locked") or 0)
        with self._lock:
            for cid, entry in (saved or {}).items():
                c = self.channels.get(cid)
                if c and not c.broadcast_id and isinstance(entry, dict) and entry.get("stream"):
                    c.broadcast_id = str(entry["stream"])
                    c.watched, c.streak_done = int(entry.get("watched") or 0), bool(entry.get("done"))

    def _remember_streaks(self, now=False):
        if not self.memory or (not now and time.monotonic() - self._remembered_at < 60):
            return
        with self._lock:
            state = {c.id: {"stream": c.broadcast_id, "watched": min(c.watched, STREAK_SECONDS), "done": c.streak_done}
                     for c in self.channels.values() if c.broadcast_id and (c.watched or c.streak_done)}
            if self.region_locked:
                state["region_locked"] = self.region_locked
        self._remembered_at = time.monotonic()
        if state != self._remembered:
            self._remembered = state
            try:
                self.memory.save(state)
            except OSError:
                pass

    def _housekeeping(self):
        self._follows_at = time.monotonic() + 60 * 60
        next_live = time.monotonic() + 10 * 60
        self._gift_sync_at = time.monotonic() + 5
        self._drops_at = time.monotonic() + 3  # the followed channels are loaded: check drops right away
        if self.searching:
            self._report_drops()  # the page shows "Starting…" for Twitch until the channel is chosen
        while not self._stop.is_set():
            now = time.monotonic()
            if now >= self._drops_at:
                self._drops_at = now + DROPS_SYNC_SECONDS
                self._sync_drops()
            if now >= self._target_at:
                self._target_at = now + DROP_TARGET_SECONDS
                try:
                    self._choose_drop_target()
                finally:
                    # at start-up keep looking until the campaigns are known
                    if self.searching and (self._drops_synced or self._drops_error or not self.settings().get("twitch_drops", True)):
                        self.searching = False
                        self._report_drops()
                self._check_manual()
            if now >= self._gift_sync_at:
                self._gift_sync_at = now + 30 * 60
                self._sync_gift_subs()
                self._import_past_subs()
                self.loaded.setdefault("subs", ("ok", ""))  # how many: counted from the saved ones
            if now >= next_live:
                next_live = now + 10 * 60
                self._call(self._refresh_live)
            if now >= self._follows_at:
                self._follows_at = now + 60 * 60
                self._load_channels()
            if self.state != "running":
                return
            # wake within a second when a refresh asks for a check now
            for _ in range(15):
                if min(self._drops_at, self._target_at, self._follows_at) <= time.monotonic() or self._sleep(1):
                    break

    def _check_manual(self):
        """The channels added with Add link: which exist and are live."""
        wanted = [str(e.get("channel") or "").lower() for e in self.settings().get("twitch_manual") or []
                  if str(e.get("account") or "").lower() == self.login.lower() and e.get("channel")]
        if not wanted:
            self._manual = {}
            return
        try:
            found = self._call(self.client.channels_by_login, wanted) or {}
        except tw.SignInNeeded:
            raise
        except Exception:
            return
        manual = {}
        for login in wanted:
            info = found.get(login)
            if not info:
                continue
            c = self._channel(info["id"]) or self._manual.get(login) or Channel(info["id"], info["login"], info["name"])
            c.online = info["live"]
            manual[login] = c
        self._manual = manual

    def _refresh_live(self):
        """Backup for missed stream-up/stream-down messages."""
        live = self.client.live_streams(list(self.channels))
        with self._lock:
            for cid, c in self.channels.items():
                if cid in live and not c.online:
                    c.went_live(live[cid])
                elif cid not in live and c.online:
                    c.went_offline()

    # ---- gift subs -----------------------------------------------------------------------

    def _sync_gift_subs(self):
        try:
            found = self._call(self.client.gift_subs)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            self._log(f"[{self.login}] Couldn't check gift subs: {exc}")
            self.loaded["subs"] = ("bad", "Twitch didn't give these. The app tries again by itself.")
            return
        self.loaded.pop("subs", None)
        saved = self.store.load() or {}
        first = not saved.get("subs_synced")
        subs = []
        everything = None
        try:
            everything = self._call(self.client.all_subs)
        except tw.SignInNeeded:
            raise
        except Exception:
            everything = None
        gift_ids = {g["id"] for g in found}
        for own in everything or []:
            if own["kind"] == "gift" or own["id"] in gift_ids:
                continue
            ends = _iso_utc(str(own["ends_at"]).replace("Z", "+00:00"))
            if ends:
                # one entry per subscription (its id stays the same when it renews)
                subs.append({
                    "key": f"twitch|{self.login}|{own['channel'].lower()}|{own['kind']}|{own['id']}",
                    "platform": "twitch", "kind": own["kind"], "account": self.login, "channel": own["channel"],
                    "tier": own["tier"], "gifter": "", "received_at": "" if first else _now_iso(), "ends_at": ends,
                    "renews": own.get("renews", False), "source": "twitch", "update": True,
                })
        for g in found:
            ends = _iso_utc(str(g["ends_at"]).replace("Z", "+00:00"))
            if not ends:
                continue
            subs.append({
                "key": f"twitch|{self.login}|{g['channel'].lower()}|{ends[:16]}", "platform": "twitch", "kind": "gift",
                "account": self.login, "channel": g["channel"], "tier": g["tier"], "gifter": g["gifter"],
                "received_at": "" if first else _now_iso(), "ends_at": ends, "source": "twitch",
            })
        new = self.on_subs(subs, first) or []
        for sub in [n for n in new if n.get("kind", "gift") == "gift"]:
            self._log(f"[{self.login}] {sub['tier'] or 'Sub'} Gift Sub from {sub['gifter'] or 'Anonymous'} "
                      f"for {sub['channel']}, ends at {sub['ends_at'][:16].replace('T', ' ')} UTC", sub["channel"])
        if first:
            saved["subs_synced"] = True
            self.store.save(saved)

    def _import_past_subs(self):
        """Once per account: the subs from before the app. Each list is read until it worked, three tries per start."""
        saved = self.store.load() or {}
        done = list(saved.get("past_subs") or [])
        if not saved.get("subs_synced") or len(done) == 2 or self._past_subs_tries >= 3:
            return
        self._past_subs_tries += 1
        lists = {}
        for name, ask in (("bought", self.client.bought_subs), ("ended", self.client.ended_subs)):
            if name in done:
                continue
            try:
                lists[name] = self._call(ask)
            except tw.SignInNeeded:
                raise
            except Exception as exc:
                if self._past_subs_tries == 1:
                    self._log(f"[{self.login}] Couldn't read your {name} subs from Twitch: {exc}")
        if not lists:
            return
        added = self.on_past_subs(lists.get("bought") or [], lists.get("ended") or [])
        told = [f"{len(lists[n])} {n}" for n in lists]
        self._log(f"[{self.login}] Twitch lists {' and '.join(told)} subs from before, {added} new in your history.")
        saved = self.store.load() or {}
        saved["past_subs"] = done + list(lists)
        self.store.save(saved)

    # ---- websockets ----------------------------------------------------------------------

    def _topics(self):
        uid = self.client.user_id
        topics = [f"community-points-user-v1.{uid}", f"user-subscribe-events-v1.{uid}", f"onsite-notifications.{uid}",
                  f"predictions-user-v1.{uid}", f"user-drop-events.{uid}"]
        with self._lock:
            for cid in self.channels:
                topics += [f"video-playback-by-id.{cid}", f"raid.{cid}", f"community-moments-channel-v1.{cid}",
                           f"predictions-channel-v1.{cid}"]
        return topics

    def _socket_manager(self, gen):
        """One thread per 50 topics; all of them start again when the followed channels change."""
        while self._alive(gen):
            version = self._topics_version
            topics = self._topics()
            chunks = [topics[i:i + TOPICS_PER_SOCKET] for i in range(0, len(topics), TOPICS_PER_SOCKET)]
            threads = [threading.Thread(target=self._socket_loop, args=(chunk, version, gen), daemon=True)
                       for i, chunk in enumerate(chunks)]
            for thread in threads:
                thread.start()
                if self._sleep(0.5):
                    return
            while self._alive(gen) and self._topics_version == version:
                self._sleep(5)

    def _live_state(self, topics, ok, why=""):
        """Say once in the log that the live connection for this account's points broke or works again."""
        if not any(t.startswith("community-points-user") for t in topics) or self._live is ok:
            return
        before, self._live = self._live, ok
        if ok:
            self._log(f"[{self.login}] Live connection to Twitch is up{' again' if before is False else ''}: "
                      "points, bonus chests, streaks and predictions come in.")
        else:
            self._log(f"[{self.login}] No live connection to Twitch ({why}); trying again. Points and bonus chests "
                      "are checked every 5 minutes meanwhile.")

    def _socket_loop(self, topics, version, gen):
        delay = 5
        url = HERMES_URL
        while self._alive(gen) and self._topics_version == version:
            ws = WebSocket(url, origin="https://www.twitch.tv", user_agent=tw.UA_WEB)
            why = "the connection closed"
            planned = False
            try:
                ws.connect()
                self._sockets.append(ws)
                welcome = json.loads(ws.recv(15) or "{}")
                keepalive = int((welcome.get("welcome") or {}).get("keepaliveSec") or 10)
                url = HERMES_URL
                self._listen(ws, topics, version, gen, keepalive)
            except tw.SignInNeeded as exc:
                self._set_state("sign_in", str(exc))
                self._log(f"[{self.login}] {exc}")
                return
            except Reconnect as exc:
                planned, url = True, exc.url or HERMES_URL
            except Exception as exc:
                why = str(exc) or type(exc).__name__
            finally:
                ws.close()
                if ws in self._sockets:
                    self._sockets.remove(ws)
            if planned and url != HERMES_URL:
                continue
            if not self._alive(gen) or self._topics_version != version:
                return
            self._live_state(topics, False, why)
            if self._sleep(delay):
                return
            delay = 5 if self._live else min(delay * 2, 120)

    def _listen(self, ws, topics, version, gen, keepalive):
        """Sign in, then subscribe, then pass on what comes in.

        Twitch handles what we send side by side: a topic asked for before the sign-in is done gets
        "unauthorized", so nothing is asked before that. A refused topic is asked again a few times."""
        subscriptions = {}  # subscription id -> topic
        tries = {}  # topic -> times asked
        again = []  # (when, topic)
        signed_in = False
        opened = time.monotonic()

        def send(kind, **body):
            ws.send(json.dumps({"id": _rid(), "type": kind, kind: body,
                                "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")}))

        def subscribe(topic):
            sid = _rid()
            subscriptions[sid] = topic
            tries[topic] = tries.get(topic, 0) + 1
            send("subscribe", id=sid, type="pubsub", pubsub={"topic": topic})

        send("authenticate", token=self.client.token)
        while self._alive(gen) and self._topics_version == version:
            raw = ws.recv(keepalive + 20)
            if raw is None:
                raise Closed("no keepalive")
            message = json.loads(raw)
            kind = message.get("type")
            if kind == "notification":
                note = message.get("notification") or {}
                topic = subscriptions.get((note.get("subscription") or {}).get("id"))
                body = note.get("pubsub")
                if topic and body:
                    self._handle(topic, json.loads(body) if isinstance(body, str) else body)
            elif kind == "reconnect":
                raise Reconnect((message.get("reconnect") or {}).get("url"))
            elif kind == "authenticateResponse":
                result = message.get("authenticateResponse") or {}
                if result.get("result") != "ok":
                    self._refresh()
                    raise Closed("Twitch refused the sign-in")
                if not signed_in:
                    signed_in = True
                    for topic in topics:
                        subscribe(topic)
            elif kind == "subscribeResponse":
                result = message.get("subscribeResponse") or {}
                topic = subscriptions.get((result.get("subscription") or {}).get("id"))
                if topic and result.get("result") == "ok":
                    if topic.startswith("community-points-user"):
                        self._live_state(topics, True)
                elif topic:
                    if tries[topic] <= SUBSCRIBE_RETRIES:
                        again.append((time.monotonic() + 5 * tries[topic], topic))
                    elif topic.startswith("community-points-user"):
                        raise Closed(f"Twitch refused your points: {result.get('error') or result.get('errorCode') or 'no reason'}")
            if not signed_in and time.monotonic() - opened > 30:
                raise Closed("no answer to the sign-in")
            now = time.monotonic()
            for entry in [e for e in again if e[0] <= now]:
                again.remove(entry)
                subscribe(entry[1])

    def _check_points(self):
        """The watched channels' balance and bonus chest, asked directly: works without the live connection."""
        now = time.monotonic()
        if now - self._points_checked_at < POINTS_CHECK_SECONDS or not self.settings().get("twitch_points", True):
            return
        self._points_checked_at = now
        watched = [c for c in self.watching if c.id in self.channels]
        try:
            contexts = self._call(self.client.points_contexts, [c.login for c in watched]) if watched else {}
        except tw.SignInNeeded:
            raise
        except Exception:
            return
        for c in watched:
            ctx = contexts.get(c.login) or {}
            balance = ctx.get("balance")
            c.bonus = ctx.get("bonus") or 0.0
            if balance is not None and balance != c.balance:
                c.unpaid = 0
                gain = balance - (c.balance or 0)
                c.balance = balance
                if gain > 0:
                    self._log(f"+{gain} → {c.name} ({short(balance)}) - found by checking.", c)
                self.on_points(self.login, c.login, balance, "Watch", None)
            if ctx.get("claim_id"):
                self._claim_bonus(c, ctx["claim_id"])
            self._give_to_goals(c, ctx.get("goals") or [])

    def _give_to_goals(self, c, goals):
        """Community goals: give what the channel still asks, up to its maximum per viewer. Off unless switched on."""
        if not self.settings().get("twitch_community_goals", False):
            return
        goals = [g for g in goals if g.get("status") == "STARTED" and g.get("isInStock")]
        if not goals:
            return
        try:
            given = self._call(self.client.goal_contributions, c.login)
            for goal in goals:
                left = int(goal.get("amountNeeded") or 0) - int(goal.get("pointsContributed") or 0)
                mine = int(goal.get("perStreamUserMaximumContribution") or 0) - given.get(str(goal["id"]), 0)
                amount = min(left, mine, c.balance or 0)
                if amount > 0:
                    self._call(self.client.give_to_goal, c.id, goal["id"], amount)
                    c.balance -= amount
                    self._log(f"{c.name}: gave {amount:,} points to the goal \"{goal.get('title', '')}\".", c)
                    self.on_points(self.login, c.login, c.balance, "Goal", None)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            self._log(f"{c.name}: couldn't give points to the goal: {exc}", c)

    def _handle(self, topic, message):
        name, _, ids = topic.partition(".")
        data = message.get("data") if isinstance(message.get("data"), dict) else {}
        kind = message.get("type", "")
        try:
            if name == "community-points-user-v1":
                self._points_message(kind, data)
            elif name == "video-playback-by-id":
                self._playback_message(ids, kind)
            elif name == "raid":
                self._raid_message(ids, kind, message.get("raid") or {})
            elif name == "predictions-channel-v1":
                self._prediction_event(ids, kind, data.get("event") or {})
            elif name == "predictions-user-v1":
                self._prediction_result(kind, data.get("prediction") or {})
            elif name == "user-drop-events":
                self._drop_message(kind, data)
            elif name == "community-moments-channel-v1" and kind == "active":
                self._moment(ids, data.get("moment_id"))
            elif name in ("user-subscribe-events-v1", "onsite-notifications"):
                if name == "user-subscribe-events-v1" or "sub" in json.dumps(message)[:4000].lower():
                    self._gift_sync_at = min(self._gift_sync_at, time.monotonic() + 10)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            self._log(f"[{self.login}] Twitch event {kind} failed: {exc}")

    def _channel(self, cid):
        with self._lock:
            return self.channels.get(str(cid))

    def _points_message(self, kind, data):
        if kind == "points-earned":
            balance = tw.dig(data, "balance", "balance")
            c = self._channel(tw.dig(data, "balance", "channel_id") or data.get("channel_id"))
            gain = tw.dig(data, "point_gain", "total_points") or 0
            reason = tw.dig(data, "point_gain", "reason_code") or "WATCH"
            if not c or balance is None:
                return
            c.balance = balance
            c.unpaid = 0
            event = None
            if reason == "WATCH_STREAK":
                c.streak_done = True
                self._remember_streaks(now=True)
                event = ("streak", f"+{gain} - Watch Streak")
            self._log(f"+{gain} → {c.name} ({short(balance)}) - Reason: {reason}.", c)
            self.on_points(self.login, c.login, balance, reason.replace("_", " ").title(), event)
        elif kind == "claim-available":
            c = self._channel(tw.dig(data, "claim", "channel_id"))
            claim_id = tw.dig(data, "claim", "id")
            if c and claim_id:
                self._claim_bonus(c, claim_id)
        elif kind == "points-spent":
            c = self._channel(tw.dig(data, "balance", "channel_id"))
            balance = tw.dig(data, "balance", "balance")
            if c and balance is not None:
                c.balance = balance
                self.on_points(self.login, c.login, balance, "Spent", None)

    def _claim_bonus(self, c, claim_id):
        if not self.settings().get("twitch_bonus_chests", True):
            return
        self._log(f"Claiming the bonus for {c.name}!", c)
        self._call(self.client.claim_points, c.id, claim_id)
        self.on_notify("twitch_bonus", "Bonus chest claimed", c.name)

    def _moment(self, cid, moment_id):
        c = self._channel(cid)
        if c and moment_id and self.settings().get("twitch_bonus_chests", True):
            self._log(f"Claiming the moment for {c.name}!", c)
            self._call(self.client.claim_moment, moment_id)

    def _playback_message(self, cid, kind):
        c = self._channel(cid)
        if not c:
            return
        if kind == "stream-up" and not c.online:
            c.went_live("")
            c.info_at = 0.0
            self._log(f"{c.name} is live!", c)
            self.on_notify("twitch_live", f"{c.name} is live", f"twitch.tv/{c.login}")
        elif kind == "viewcount" and not c.online:
            c.went_live("")
        elif kind == "stream-down" and c.online:
            c.went_offline()
            self._log(f"{c.name} went offline.", c)
            if self.drop_target and self.drop_target[0].id == c.id:
                self._target_at = 0  # the drop channel left: find the next one now

    def _raid_message(self, cid, kind, raid):
        if kind != "raid_update_v2" or not raid.get("id") or raid["id"] in self._raids:
            return
        if not self.settings().get("twitch_follow_raids", True):
            return
        self._raids.add(raid["id"])
        source = self._channel(cid)
        self._log(f"Joining raid from {source.name if source else cid} to {raid.get('target_display_name') or raid.get('target_login')}!",
                  source)
        self._call(self.client.join_raid, raid["id"])
        self.on_notify("twitch_raid", "Raid followed",
                       f"{source.name if source else cid} to {raid.get('target_display_name') or raid.get('target_login')}")

    # ---- predictions -----------------------------------------------------------------------

    def _prediction_event(self, cid, kind, event):
        event_id = event.get("id")
        c = self._channel(cid)
        if not event_id or not c or kind not in ("event-created", "event-updated"):
            return
        with self._lock:
            entry = self._predictions.setdefault(event_id, {"event": event, "timer": None, "placed": None, "channel": c})
            entry["event"] = event
            if len(self._predictions) > 200:
                for old in list(self._predictions)[:50]:
                    self._predictions.pop(old, None)
        status = event.get("status")
        if status != "ACTIVE":
            if entry["timer"] and not entry["placed"]:
                entry["timer"].cancel()
            return
        if entry["timer"] or not self.settings().get("twitch_predictions", True) or self._bets_blocked():
            return
        bet = self.settings().get("twitch_bet") or {}
        try:
            opened = datetime.fromisoformat(str(event.get("created_at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            opened = time.time()
        wait = max(0.0, opened + bet_delay(event, bet) - time.time())
        entry["timer"] = threading.Timer(wait, self._place_bet, args=(event_id,))
        entry["timer"].daemon = True
        entry["timer"].start()
        self._log(f"{c.name}: prediction \"{event.get('title', '')}\" opened, betting in {int(wait)}s.", c)

    def _bets_blocked(self):
        """Twitch refused a bet for the country less than a week ago."""
        return time.time() - self.region_locked < REGION_RETRY_SECONDS

    def _place_bet(self, event_id):
        with self._bet_lock:
            self._place_bet_now(event_id)

    def _place_bet_now(self, event_id):
        if self._stop.is_set():
            return
        entry = self._predictions.get(event_id) or {}
        event, c = entry.get("event") or {}, entry.get("channel")
        settings = self.settings()
        if not c or event.get("status") != "ACTIVE" or entry.get("placed") or not settings.get("twitch_predictions", True) \
                or self._bets_blocked():
            return
        if not c.online:
            self._log(f"{c.name}: skipped the prediction, the stream is offline.", c)
            return
        choice = choose_bet(event, c.balance, settings.get("twitch_bet") or {})
        if not choice:
            self._log(f"{c.name}: skipped \"{event.get('title', '')}\" (too few points or no clear side).", c)
            return
        outcome, amount = choice
        try:
            self._call(self.client.make_prediction, event_id, outcome["id"], amount)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            if "REGION_LOCKED" in str(exc):
                self.region_locked = time.time()
                self._remember_streaks(now=True)
                self._log(f"{c.name}: Twitch doesn't allow predictions in your country. Trying again in a week.", c)
                return
            self._log(f"{c.name}: prediction failed: {exc}", c)
            return
        if self.region_locked:
            self.region_locked = 0.0
            self._remember_streaks(now=True)
        entry["placed"] = {"outcome": outcome.get("title", ""), "points": amount}
        title = outcome.get("title", "")
        self._log(f"{c.name}: placed {amount:,} points on {title} - \"{event.get('title', '')}\".", c)
        self.on_points(self.login, c.login, c.balance or 0, "Prediction", ("prediction", f"Prediction made: {amount} on {title}"))

    def _prediction_result(self, kind, prediction):
        if kind != "prediction-result":
            return
        result = prediction.get("result") or {}
        c = self._channel(prediction.get("channel_id"))
        if not c or not result.get("type"):
            return
        spent = int(prediction.get("points") or 0)
        won = int(result.get("points_won") or 0)
        kind = str(result["type"]).upper()
        if kind == "WIN":
            text, marker = f"WIN: +{won - spent}", "win"
        elif kind == "LOSE":
            text, marker = f"LOSE: -{spent}", "lose"
        else:
            text, marker = "REFUND", None
        self._log(f"{c.name}: prediction result {text}.", c)
        self.on_notify("prediction_result", f"Prediction at {c.name}", text)
        if marker:
            balance = (c.balance or 0) + (won if kind == "WIN" else 0)
            c.balance = balance
            self.on_points(self.login, c.login, balance, "Prediction", (marker, text))

    # ---- drops ---------------------------------------------------------------------------

    def _drop_game_channels(self):
        """One live channel with drops on for every game that has one, so every running campaign is found."""
        if time.monotonic() >= self._drop_games_at:
            try:
                self._drop_games = self._call(self.client.drop_game_channels) or {}
                self._drop_games_at = time.monotonic() + DROP_GAMES_SECONDS
            except tw.SignInNeeded:
                raise
            except Exception as exc:
                self._drop_games_at = time.monotonic() + 5 * 60
                self._log(f"[{self.login}] Couldn't list the Twitch streams with drops: {exc}")
        return list(self._drop_games.values())

    def _sync_drops(self):
        settings = self.settings()
        if not settings.get("twitch_drops", True):
            with self._lock:
                self.campaigns, self.drop_target = {}, None
            self.loaded.update(drops=("skip", "Off"), claimed=("skip", "Off"))
            self._report_drops()
            return
        try:
            with self._lock:
                live_ids = [c.id for c in self.channels.values() if c.online]
            games = list(settings.get("auto_add_games") or [])
            campaigns = self._call(self.client.drop_campaigns, live_ids + self._drop_game_channels(), games)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            self._drops_error = str(exc)
            problem = "Twitch didn't give these. The app tries again by itself."
            self.loaded.update(drops=("bad", problem), claimed=("bad", problem))
            self._log(f"[{self.login}] Couldn't check Twitch drops: {exc}")
            self._report_drops()
            return
        self.on_import("reading")
        read = True
        try:
            progress, claimed = self._call(self.client.drop_inventory)
        except tw.SignInNeeded:
            raise
        except Exception as exc:
            # without progress the campaigns still show; claiming waits for the next check
            progress, claimed, read = {}, [], False
            self.on_import("failed")
            self.loaded["claimed"] = ("bad", "Twitch didn't give these. The app tries again by itself.")
            self._log(f"[{self.login}] Couldn't read Twitch drop progress: {exc}")
        self._drops_error = ""
        counts = getattr(self.client, "last_dashboard", None)
        summary = ", ".join(f"{n} {s.lower()}" for s, n in sorted((counts or {}).items()))
        if summary and summary != self._drops_summary:
            self._drops_summary = summary
            self._log(f"[{self.login}] Twitch lists drop campaigns: {summary}.")
        now = _now_iso()
        fresh = {}
        for c in campaigns:
            if c["ends_at"] and c["ends_at"][:19] <= now:
                continue
            for d in c["drops"]:
                got = progress.get(d["id"])
                if got:
                    d.update(current=got["current"], claimed=got["claimed"], instance_id=got["instance_id"])
            fresh[c["id"]] = c
        self._mark_claimed(fresh, progress, claimed)
        with self._lock:
            self.campaigns = fresh
            self._drops_synced = datetime.now(timezone.utc).isoformat()
        self.loaded["drops"] = ("ok", f"{len(fresh)} running")
        self._target_at = 0  # pick the drop channel again now that the campaigns are known
        listed = sorted((e["id"], e["at"], e.get("count") or 0) for e in claimed)
        added = 0
        if read and claimed and listed != self._history_seen:
            benefits = {b["id"]: (c, b) for c in campaigns for d in c["drops"] for b in d["benefits"] if b["id"]}
            added = self.on_claimed([self._history_entry(e, benefits) for e in claimed], True) or 0
            if added or self._history_seen is None:
                self._log(f"[{self.login}] Twitch lists {len(claimed)} claimed drops, {added} new in your history.")
            self._history_seen = listed
        if read:
            self.on_import("done", len(claimed), added)
            self.loaded["claimed"] = ("ok", str(len(claimed)))
        for c in fresh.values():
            if not c["connected"] and open_drops(c) and c["id"] not in self._said and self._wants_game(c, settings):
                self._said.add(c["id"])
                self._log(f"[{self.login}] {c['game']}: link your account for \"{c['name']}\" first"
                          + (f" ({c['link_url']})." if c["link_url"] else "."))
        self._claim_ready()
        self._report_drops()

    def _mark_claimed(self, campaigns, progress, claimed):
        """Twitch takes a campaign off the in-progress list once everything in it is claimed, so it would look new.
        What you got while it ran tells it apart, unless another running campaign gives the same reward."""
        got = {e["id"]: e["at"][:19] for e in claimed if e["id"] and e["at"]}

        def during(d, benefit):
            at = got.get(benefit["id"])
            return bool(at) and (d["starts_at"] or "")[:19] <= at and (not d["ends_at"] or at < d["ends_at"][:19])

        givers = {}
        for c in campaigns.values():
            for d in c["drops"]:
                for b in d["benefits"]:
                    if during(d, b):
                        givers.setdefault(b["id"], set()).add(c["id"])
        for c in campaigns.values():
            if any(d["id"] in progress for d in c["drops"]):
                continue  # Twitch says itself how far this one is
            before = {d["id"] for d in (self.campaigns.get(c["id"]) or {}).get("drops") or [] if d["claimed"]}
            for d in c["drops"]:
                d["claimed"] = d["id"] in before or bool(d["benefits"]) and all(
                    during(d, b) and len(givers[b["id"]]) == 1 for b in d["benefits"])

    def _wants_game(self, campaign, settings):
        games = [str(g).lower() for g in settings.get("auto_add_games") or []]
        return settings.get("twitch_drops_all", False) or (campaign.get("game") or "").lower() in games

    def _history_entry(self, event, benefits=None):
        """A claimed reward from the inventory, filled in from its campaign when that is still listed."""
        entry = {"key": f"twitch|{self.login}|{event['id']}", "platform": "twitch", "account_id": f"twitch:{self.login}",
                 "account": self.login, "reward": event["name"], "image": event["image"], "campaign_id": "",
                 "campaign": event["name"], "game": event["game"], "game_image": "", "claimed_at": event["at"],
                 "campaign_starts_at": "", "campaign_ends_at": "", "by_miner": False, "link": "",
                 "count": event.get("count") or 0}
        found = (benefits or {}).get(event["id"])
        if found:
            c, b = found
            entry.update(reward=b["name"] or entry["reward"], image=b["image"] or entry["image"], campaign_id=c["id"],
                         campaign=c["name"] or entry["campaign"], game=c["game"] or entry["game"],
                         game_image=box_art(c["game_image"]), campaign_starts_at=c["starts_at"],
                         campaign_ends_at=c["ends_at"], link=c.get("details_url") or "")
        return entry

    def _claim_ready(self):
        with self._lock:
            ready = [(c, d) for c in self.campaigns.values() if c["connected"]
                     for d in c["drops"] if d["instance_id"] and not d["claimed"]]
        for c, d in ready:
            try:
                ok = self._call(self.client.claim_drop, d["instance_id"])
            except tw.SignInNeeded:
                raise
            except Exception as exc:
                self._log(f"[{self.login}] Couldn't claim {d['name']}: {exc}")
                continue
            if not ok:
                status = getattr(self.client, "last_claim_status", "") or "no answer"
                if self._claim_said.get(d["id"]) != status:
                    self._claim_said[d["id"]] = status
                    self._log(f"[{self.login}] Twitch didn't hand out {d['name']} yet ({status}); trying again soon.")
                continue
            d["claimed"] = True
            reward = ", ".join(b["name"] for b in d["benefits"]) or d["name"]
            self._log(f"[{self.login}] Claimed {reward} - {c['game']} ({c['name']}).")
            now = datetime.now(timezone.utc).isoformat()
            image = d["benefits"][0]["image"] if d["benefits"] else ""
            entries = [{"key": f"twitch|{self.login}|{b['id'] or d['id']}", "platform": "twitch",
                        "account_id": f"twitch:{self.login}", "account": self.login, "reward": b["name"],
                        "image": b["image"] or image, "campaign_id": c["id"], "campaign": c["name"], "game": c["game"],
                        "game_image": box_art(c["game_image"]), "claimed_at": now, "campaign_starts_at": c["starts_at"],
                        "campaign_ends_at": c["ends_at"], "by_miner": True, "link": c.get("details_url") or ""}
                       for b in (d["benefits"] or [{"id": d["id"], "name": d["name"], "image": ""}])]
            self.on_claimed(entries, False)
        if ready:
            self._report_drops()
        self._retry_pending_claims()

    def _retry_pending_claims(self):
        """A drop watched to the end but not claimed yet: Twitch gives its claim id a little later, so check the
        inventory again soon instead of waiting for the next full check (and keep watching for other drops)."""
        with self._lock:
            pending = [(c, d) for c in self.campaigns.values() for d in c["drops"]
                       if not d["claimed"] and not d["subs"] and d["required"] > 0 and d["current"] >= d["required"]]
        for c, d in pending:
            if d["id"] not in self._claim_said:
                self._claim_said[d["id"]] = ""
                why = "" if c["connected"] else " Link your account for it first."
                self._log(f"[{self.login}] {c['game']}: {d['name']} is fully watched; waiting for Twitch to let "
                          f"it be claimed.{why}")
        if pending:
            self._drops_at = min(self._drops_at, time.monotonic() + CLAIM_RETRY_SECONDS)

    def _drop_message(self, kind, data):
        drop_id = str(data.get("drop_id") or "")
        with self._lock:
            found = [(c, d) for c in self.campaigns.values() for d in c["drops"] if d["id"] == drop_id]
        if kind == "drop-progress" and found:
            c, d = found[0]
            current = int(data.get("current_progress_min") or 0)
            required = int(data.get("required_progress_min") or d["required"])
            before, d["current"], d["required"] = d["current"], current, required or d["required"]
            self._drop_watch["progress_at"] = time.monotonic()
            target = self._channel(data.get("channel_id")) or self._extra.get(str(data.get("channel_id")))
            if current != before and (current % 10 == 0 or current >= d["required"] or before == 0):
                done = sum(1 for x in c["drops"] if x["claimed"] or x["current"] >= x["required"])
                self._log(f"{target.name if target else c['game']}: {c['game']}: {d['name']}: "
                          f"{current}/{d['required']} min ({done}/{len(c['drops'])} drops)", target)
            if current >= d["required"]:
                self._drops_at = min(self._drops_at, time.monotonic() + 30)  # its claim id comes with the inventory
            self._report_drops()
        elif kind == "drop-claim":
            instance = data.get("drop_instance_id")
            if found and instance:
                found[0][1]["instance_id"] = instance
                self._claim_ready()
            else:
                self._drops_at = min(self._drops_at, time.monotonic() + 10)

    def _choose_drop_target(self):
        """The channel to watch for drops, per campaign in priority order:
        1. a followed channel streaming the game with drops on (the current one, else the most viewers);
           when Twitch's list of drop streams can't be checked, any followed channel streaming the game.
           With points first, one you didn't add only on a channel that would be watched for points anyway
        2. if the campaign may run anywhere: the biggest stream with drops on
        3. nothing found, not points first, and a watch slot has nothing else to do: the rest in order, on
           the biggest stream (checked again every few minutes, so a campaign higher up takes over)
        """
        settings = self.settings()
        if not settings.get("twitch_drops", True) or settings.get("twitch_drops_paused", False):
            if self.drop_target:
                self._set_drop_target(None)
            return
        with self._lock:
            campaigns = dict(self.campaigns)
            followed_live = [c for c in self.channels.values() if c.online]
        wanted = wanted_campaigns(campaigns, settings)
        if not wanted:
            self._set_drop_target(None)
            return
        now = time.monotonic()
        mode = drops_mode(settings)
        earning = self._points_order()[:SLOTS]  # what the slots would do without drops
        spare = len(earning) < SLOTS
        costs_nothing = {c.id for c in earning}
        try:
            games = self._call(self.client.stream_games, [c.id for c in followed_live], True) if followed_live else {}
        except tw.SignInNeeded:
            raise
        except Exception:
            games = {}
        viewers = {}
        for c in followed_live:
            if c.id in games:
                c.game_id, c.game = games[c.id][0], games[c.id][1]
                viewers[c.id] = games[c.id][2] if len(games[c.id]) > 2 else 0
        current = self.drop_target[0].id if self.drop_target else ""
        streams = {}  # game name: live streams with drops on, most viewers first (None: couldn't check)

        def drop_streams(game):
            if game not in streams:
                try:
                    streams[game] = self._call(self.client.drop_streams, game, 100)
                except tw.SignInNeeded:
                    raise
                except Exception:
                    streams[game] = None
            return streams[game]

        for campaign, anywhere in wanted:
            allowed = {a["id"] for a in campaign["allowed"]} if campaign["allowed"] is not None else None
            on_game = [c for c in followed_live if c.game_id == campaign["game_id"]
                       and (allowed is None or c.id in allowed) and self._skip_until.get(c.id, 0) <= now
                       and (mode != "followed" or anywhere or spare or c.id in costs_nothing)]
            order = lambda c: (c.id != current, -viewers.get(c.id, 0), -(c.balance or 0))
            if on_game:
                listed = drop_streams(campaign["game"]) if allowed is None else None
                # a full page may leave out smaller channels: then a followed one counts as unknown, not off
                enabled = {s["id"] for s in listed} if listed is not None and len(listed) < 100 else None
                sure = [c for c in on_game if allowed is not None or enabled is None or c.id in enabled]
                if sure:
                    self._set_drop_target(sorted(sure, key=order)[0], campaign, "a channel you follow")
                    return
            if anywhere:
                found = self._find_drop_channel(campaign, allowed, current, now)
                if found:
                    self._set_drop_target(found[0], campaign, found[1])
                    return
        if mode == "auto" and spare:
            for campaign, anywhere in wanted:
                if anywhere:
                    continue
                allowed = {a["id"] for a in campaign["allowed"]} if campaign["allowed"] is not None else None
                found = self._find_drop_channel(campaign, allowed, current, now)
                if found:
                    self._set_drop_target(found[0], campaign, f"{found[1]}; nothing else to farm")
                    return
        self._set_drop_target(None)

    def _find_drop_channel(self, campaign, allowed, current, now):
        """(channel, why) for the biggest stream with drops on for a campaign, or None."""
        try:
            if allowed is not None:
                ids = [a["id"] for a in campaign["allowed"]][:100]
                games = self._call(self.client.stream_games, ids, True)
                names = {a["id"]: a for a in campaign["allowed"]}
                options = [{"id": i, "login": names[i]["login"], "name": names[i]["name"],
                            "viewers": info[2] if len(info) > 2 else 0}
                           for i, info in games.items() if info[0] == campaign["game_id"]]
            else:
                options = self._call(self.client.drop_streams, campaign["game"], 100)
        except tw.SignInNeeded:
            raise
        except Exception:
            return None
        options = [o for o in options or [] if self._skip_until.get(o["id"], 0) <= now]
        if not options:
            return None
        options.sort(key=lambda o: (o["id"] != current, -o["viewers"]))
        pick = options[0]
        c = self._channel(pick["id"]) or self._extra.get(pick["id"]) or Channel(pick["id"], pick["login"], pick["name"])
        c.went_live()
        c.game_id, c.game = campaign["game_id"], campaign["game"]
        if pick["id"] not in self.channels:
            self._extra = {pick["id"]: c}
        return c, f"top stream, {pick['viewers']:,} viewers" if pick["viewers"] else "a channel with drops on"

    def _set_drop_target(self, channel, campaign=None, why=""):
        old = self.drop_target
        if channel is None:
            if old:
                self._log(f"[{self.login}] No Twitch drops to watch right now.")
            self.drop_target = None
        elif self.settings().get("twitch_drops_paused", False):
            return  # Stop queue was pressed while this channel was being found
        else:
            self.drop_target = (channel, campaign["id"])
            if not old or old[0].id != channel.id or old[1] != campaign["id"]:
                drop = open_drops(campaign)
                self._log(f"[{self.login}] Watching {channel.name}{f' ({why})' if why else ''} for "
                          f"{campaign['game']}: {drop[0]['name'] if drop else campaign['name']}.", channel)
                self._drop_watch = {"channel": channel.id, "since": time.monotonic(), "progress_at": time.monotonic()}
                if not old or old[0].id != channel.id:  # a new channel, not just the next campaign on it
                    try:
                        self.on_watch(channel.name, f"{campaign['game']}: {drop[0]['name'] if drop else campaign['name']}")
                    except Exception as exc:
                        self._log(f"[{self.login}] Couldn't send the watching notification: {exc}")
        self._report_drops()

    def _check_drop_stuck(self):
        """Twitch sends progress every minute; none for a long while means this channel doesn't count."""
        target = self.drop_target
        if not target:
            return
        now = time.monotonic()
        if now - max(self._drop_watch["since"], self._drop_watch["progress_at"]) > DROP_STUCK_SECONDS:
            channel = target[0]
            self._skip_until[channel.id] = now + 60 * 60
            self._log(f"[{self.login}] No drop progress on {channel.name}, trying another channel.", channel)
            self.drop_target = None
            self._target_at = 0  # choose again now

    def skip_drop_channel(self):
        """Skip creator: leave the drop channel for half an hour and pick another. Its name, or "" when none."""
        target = self.drop_target
        if not target:
            return ""
        channel = target[0]
        self._skip_until[channel.id] = time.monotonic() + 30 * 60
        self._log(f"[{self.login}] Skipped {channel.name} for drops (30 minutes).", channel)
        self.drop_target = None
        self._target_at = 0
        self._report_drops()
        return channel.name

    def drops_paused(self, paused):
        """Stop queue leaves the drop channel at once; Start queue picks one from the known campaigns
        right away and checks Twitch for news after that."""
        if paused:
            self.searching = False
            if self.drop_target:
                self._set_drop_target(None)
            else:
                self._report_drops()
        else:
            self.searching = bool(self.campaigns)
            self._target_at = 0
            self._drops_at = min(self._drops_at, time.monotonic() + 30)
            self._report_drops()

    def drops_changed(self):
        """Settings changed: check campaigns and the drop channel again soon."""
        self._drops_at = min(self._drops_at, time.monotonic() + 2)
        self._target_at = 0

    def drops_snapshot(self):
        settings = self.settings()
        with self._lock:
            target = self.drop_target
            ranked = wanted_campaigns(self.campaigns, settings)
            wanted = {c["id"]: anywhere for c, anywhere in ranked}
            priority = {c["id"]: i + 1 for i, (c, _a) in enumerate(ranked)}
            out = []
            now = _now_iso()
            for c in self.campaigns.values():
                # wanted: farmed when a channel fits; anywhere: also on channels you don't follow
                out.append({**c, "drops": [dict(d) for d in c["drops"]],
                            "watching": target[0].name if target and target[1] == c["id"] else "",
                            "wanted": c["id"] in wanted and settings.get("twitch_drops", True),
                            "anywhere": bool(wanted.get(c["id"])),
                            "added": c["id"] in (settings.get("twitch_added_drops") or []),
                            "priority": priority.get(c["id"], 0),
                            "cares": cares_about(c, settings),
                            "upcoming": bool(c["starts_at"]) and c["starts_at"][:19] > now})
        out.sort(key=lambda c: c["ends_at"] or "9999")
        return {"login": self.login, "campaigns": out, "target": target[0].name if target else "",
                "searching": self.searching and not target,
                "synced": self._drops_synced, "error": self._drops_error}

    def _report_drops(self):
        try:
            self.on_drops(self.drops_snapshot())
        except Exception:
            pass

    # ---- watching ------------------------------------------------------------------------

    def _points_order(self, skip=None):
        """Channels to watch without looking at drops: the ones added with Add link, then (when points are on)
        an open watch streak, your favourites in their order, a sub's points bonus, and the most points."""
        settings = self.settings()
        manual = [c for c in self._manual.values() if c.online and c.id != skip]
        if not settings.get("twitch_points", True):
            return manual
        streaks = settings.get("twitch_watch_streaks", True)
        favourites = {login: i for i, login in enumerate(settings.get("twitch_favourites") or [])}
        taken = {c.id for c in manual} | {skip}
        now = time.monotonic()
        with self._lock:
            live = [c for c in self.channels.values() if c.online and c.points_enabled and c.id not in taken]

        def key(c):
            open_streak = (streaks and not c.streak_done and c.watched < STREAK_SECONDS
                           and (c.offline_at is None or now - c.offline_at > STREAK_BREAK_SECONDS))
            return (0 if open_streak else 1, favourites.get(c.login.lower(), len(favourites)), -c.bonus,
                    -(c.balance or 0), c.login)

        return manual + sorted(live, key=key)

    def _pick(self):
        """What to watch: the drop channel first, then the points order."""
        target = self.drop_target[0] if self.drop_target else None
        picked = self._points_order(skip=target.id if target else None)
        if target and target.online:
            picked.insert(0, target)
        return picked[:SLOTS]

    def _watch_loop(self, gen):
        while self._alive(gen):
            started = time.monotonic()
            picked = self._pick()
            if [c.id for c in picked] != [c.id for c in self.watching]:
                self.watching = picked
                if picked:
                    self._log(f"[{self.login}] Watching {' and '.join(c.name for c in picked)}.")
                try:
                    self.on_status()
                except Exception:
                    pass
            for c in picked:
                try:
                    if self._watch_once(c):
                        c.fails = 0
                        self._set_blocked("")
                        c.watched += WATCH_SECONDS
                        self._count_unpaid(c)
                        if c.login.lower() in self._manual and self.on_manual:
                            self.on_manual(c.login.lower(), WATCH_SECONDS)
                except tw.SignInNeeded as exc:
                    try:
                        self._refresh()
                    except tw.SignInNeeded:
                        self._set_state("sign_in", str(exc))
                        self._log(f"[{self.login}] {exc}")
                        return
                except tw.Blocked as exc:
                    self._set_blocked(str(exc))
                except Exception as exc:
                    c.playlist = ""  # a new token and playlist next round
                    c.fails += 1
                    if c.fails == 3:
                        self._log(f"{c.name}: watching doesn't work right now ({exc}); trying again.", c)
            self._remember_streaks()
            try:
                self._check_points()
            except tw.SignInNeeded:
                pass  # the next watch round signs in again, or says it can't
            self._check_drop_stuck()
            self._sleep(WATCH_SECONDS - (time.monotonic() - started))

    def _set_blocked(self, why):
        if why == self.blocked:
            return
        self.blocked = why
        self._log(f"[{self.login}] {why}" if why else f"[{self.login}] Watch time reaches Twitch again.")
        try:
            self.on_status()
        except Exception:
            pass

    def _count_unpaid(self, c):
        """Watching without earning means Twitch isn't counting it: that belongs in the log, not hidden."""
        if c.id not in self.channels or not c.points_enabled:
            return
        before = c.unpaid
        c.unpaid += WATCH_SECONDS
        if before < NOT_COUNTING_SECONDS <= c.unpaid:
            self._log(f"{c.name}: {NOT_COUNTING_SECONDS // 60} minutes watched and Twitch gave no points. "
                      "Is this account watching on more than two channels, or somewhere else too?", c)

    def _watch_once(self, c):
        now = time.monotonic()
        if now - c.info_at > 10 * 60 or not c.broadcast_id:
            info = self.client.stream_info(c.login)
            c.info_at = now
            if not info:
                c.went_offline()
                return False
            c.went_live(info["broadcast_id"])
            c.game, c.game_id = info["game"], info["game_id"]
        if not c.playlist or now - c.playlist_at > 15 * 60:
            value, signature = self.client.playback_token(c.login)
            c.playlist = self.client.lowest_quality_playlist(c.login, value, signature)
            c.playlist_at = now
        self.client.watch_segments(c.playlist, c.seen)
        return self.client.minute_watched(c.id, c.login, c.broadcast_id, c.game, c.game_id)

    def _tell_again(self, seconds, *key):
        """False when a line like this was told less than so many seconds ago."""
        now = time.monotonic()
        if now - self._told.get(key, -seconds) < seconds:
            return False
        self._told[key] = now
        return True

    def _chat_message(self, line):
        """One chat line: a warning (danger word and your name), a mention, or a word you follow."""
        found = CHAT_LINE.match(line)
        if not found:
            return
        _, who, channel, text = found.groups()
        text = text.replace("\x01ACTION ", "").strip("\x01")[:300]
        before = self._chat_lines(who, channel, text)
        me = self.login.lower()
        if who == me:
            return
        at, words, danger = self._chat_words
        if at is None or time.monotonic() - at > 5:  # busy chats: not for every line
            settings = self.settings()
            words, danger = tuple(settings.get("twitch_words") or ()), tuple(settings.get("twitch_danger_words") or ())
            self._chat_words = (time.monotonic(), words, danger)
        url = f"https://www.twitch.tv/{channel}"
        to_me, mentioned = find_word(text, (me,)), find_word(text, (f"@{me}",))
        kept = None
        if to_me and find_word(text, danger):
            kept = self._keep_mention(before, who, channel, text, "warning")
            if self._tell_again(600, "danger", channel):
                self.on_notify("twitch_danger", f"Warning by {who} at {channel}", text, url, kept, True)
                return
        if mentioned:
            kept = kept or self._keep_mention(before, who, channel, text)
            if self._tell_again(60, "mention", channel):
                self.on_notify("twitch_mention", f"{who} mentions you at {channel}", text, url, kept)
            return
        word = find_word(text, words)
        if word and self._tell_again(300, "word", channel, word.lower()):
            self._log(f"\"{word}\" at {channel}: {who}: {text}", channel)
            self.on_notify("twitch_word", f"\"{word}\" at {channel}", f"{who}: {text}", url)

    def _chat_lines(self, who, channel, text):
        """Remember a message, give it to the mentions waiting for what came after, and return what came before it."""
        now = time.time()
        line = {"who": who, "text": text, "at": now}
        for waiting in list(self._chat_waiting):
            mention, where, _, until = waiting
            if where == channel and now < until:
                self.on_around(mention, "after", [line])
                waiting[2] -= 1
            if waiting[2] <= 0 or now >= until:
                self._chat_waiting.remove(waiting)
        recent = self._chat_recent.setdefault(channel, collections.deque(maxlen=CHAT_AROUND))
        before = [old for old in recent if now - old["at"] < CHAT_AROUND_SECONDS]
        recent.append(line)
        return before

    def _keep_mention(self, before, who, channel, text, kind=""):
        kept = self.on_mention(who, channel, text, kind)
        if kept:
            if before:
                self.on_around(kept, "before", before)
            self._chat_waiting.append([kept, channel, CHAT_AROUND, time.time() + CHAT_AROUND_SECONDS])
        return kept

    def _chat_removed(self, line):
        """Twitch took someone's messages away: tell when that is you (a timeout or a ban)."""
        found = CHAT_REMOVED.match(line)
        if not found or found.group(3).lower() != self.login.lower():
            return
        tags, channel = found.group(1) or "", found.group(2)
        seconds = re.search(r"(?:^|;)ban-duration=(\d+)", tags)
        if seconds:
            minutes = max(1, round(int(seconds.group(1)) / 60))
            what = f"You got a timeout of {minutes} minute{'' if minutes == 1 else 's'} at {channel}"
        else:
            what = f"You were banned at {channel}"
        self._log(what, channel)
        if self._tell_again(60, "removed", channel, bool(seconds)):
            self.on_notify("twitch_danger", what, "Open the channel to see why.", f"https://www.twitch.tv/{channel}", "", True)

    def say(self, channel, text):
        """Type a line in a channel's chat: only ever a reply the user sends."""
        if not self.client:
            raise tw.TwitchError("Twitch isn't connected yet. Try again in a moment.")
        self._call(lambda: tw.send_chat(self.client.token, self.login, channel, text))

    # ---- chat ----------------------------------------------------------------------------

    def _chat_loop(self, gen):
        """Sit in the chat of every live followed channel, without typing."""
        sock, joined, buffer = None, set(), b""
        next_sync = 0.0
        while self._alive(gen):
            if not self.settings().get("twitch_chat", True):
                if sock:
                    sock.close()
                    sock, joined = None, set()
                self._sleep(30)
                continue
            try:
                if sock is None:
                    raw = socket.create_connection(("irc.chat.twitch.tv", 6697), timeout=20)
                    sock = ssl.create_default_context().wrap_socket(raw, server_hostname="irc.chat.twitch.tv")
                    sock.sendall(f"CAP REQ :twitch.tv/tags twitch.tv/commands\r\nPASS oauth:{self.client.token}\r\nNICK {self.login}\r\n".encode())
                    joined, buffer, next_sync = set(), b"", 0.0
                if time.monotonic() >= next_sync:
                    next_sync = time.monotonic() + 30
                    with self._lock:
                        wanted = {c.login for c in self.channels.values() if c.online}
                    leave = sorted(joined - wanted)
                    if leave:
                        sock.sendall(f"PART {','.join('#' + l for l in leave)}\r\n".encode())
                        joined -= set(leave)
                    # Twitch allows 20 joins per 10 seconds
                    join = sorted(wanted - joined)[:15]
                    if join:
                        sock.sendall(f"JOIN {','.join('#' + l for l in join)}\r\n".encode())
                        joined |= set(join)
                        next_sync = time.monotonic() + 11
                sock.settimeout(5)
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    raise OSError("chat closed")
                buffer += chunk
                *lines, buffer = buffer.split(b"\r\n")
                for line in lines:
                    if line.startswith(b"PING"):
                        sock.sendall(b"PONG" + line[4:] + b"\r\n")
                        continue
                    try:
                        if b" PRIVMSG #" in line:
                            self._chat_message(line.decode("utf-8", "replace"))
                            continue
                        if b" CLEARCHAT #" in line:
                            self._chat_removed(line.decode("utf-8", "replace"))
                            continue
                    except Exception as exc:  # one odd line never stops the chat
                        self._log(f"[{self.login}] Couldn't read a chat line: {exc}")
                        continue
                    if b"Login authentication failed" in line:
                        raise OSError("chat sign-in failed")
            except OSError:
                if sock:
                    sock.close()
                sock = None
                if self._sleep(60):
                    break
        if sock:
            sock.close()
