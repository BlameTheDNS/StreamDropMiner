"""Quiet hours: what would go to phones, Discord and Pushover at night waits for one summary in the morning."""
from __future__ import annotations

from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)
from core import webpush
from core.service.points import _value_at

HELD_FILE = os.path.join(DATA_DIR, "quiet_held.json")
KEEP_HELD = 300
SHOWN_IN_FULL = 5  # emergencies and logins named one by one in the summary
MESSAGE_LENGTH = 900  # Pushover takes 1024 characters

# How each event counts in the summary: (one, more)
COUNTED = {
    "watch_started": ("stream started", "streams started"),
    "drop_claimed": ("drop claimed", "drops claimed"),
    "case_claimed": ("reward case claimed", "reward cases claimed"),
    "queue_finished": ("queue finished", "queues finished"),
    "player_problem": ("Kick player problem", "Kick player problems"),
    "wont_finish": ("drop can't finish in time", "drops can't finish in time"),
    "auto_added": ("round of new Kick drops added", "rounds of new Kick drops added"),
    "gift_sub": ("gift sub", "gift subs"),
    "points_goal": ("reward you have enough points for", "rewards you have enough points for"),
    "prediction_result": ("prediction result", "prediction results"),
    "twitch_mention": ("mention", "mentions"),
    "twitch_word": ("message with your word", "messages with your word"),
    "sub_ending": ("sub reminder", "sub reminders"),
    "twitch_raid": ("raid followed", "raids followed"),
    "twitch_live": ("channel went live", "channels went live"),
    "twitch_bonus": ("bonus chest", "bonus chests"),
}
IN_FULL = ("twitch_danger", "login_needed")


def _minutes(text):
    hours, _, minutes = str(text).partition(":")
    return int(hours) * 60 + int(minutes)


def quiet_now(config, now=None):
    """Is it quiet right now? Goes by the clock of this computer or container; also over midnight."""
    if not getattr(config, "quiet_hours", False):
        return False
    start, end = _minutes(config.quiet_from), _minutes(config.quiet_until)
    now = now or datetime.now()
    at = now.hour * 60 + now.minute
    return start <= at < end if start <= end else at >= start or at < end


def summary(held, points=0):
    """The text for what was held: emergencies and logins in full, the rest counted."""
    full = [e for name in IN_FULL for e in held if e.get("event") == name]
    lines = [f"{e['title']}: {e['message']}" for e in full[:SHOWN_IN_FULL]]
    if len(full) > SHOWN_IN_FULL:
        lines.append(f"and {len(full) - SHOWN_IN_FULL} more like these, see the log")
    counts = []
    for name, (one, more) in COUNTED.items():
        count = sum(1 for e in held if e.get("event") == name)
        if count:
            counts.append(f"{count} {one if count == 1 else more}")
    if points > 0:
        counts.append(f"+{points:,} Twitch points")
    if counts:
        lines.append(", ".join(counts))
    lines += [f"{e['title']}: {e['message']}" for e in held if e.get("event") not in COUNTED and e.get("event") not in IN_FULL]
    text = "\n".join(lines)
    return text if len(text) <= MESSAGE_LENGTH else text[:MESSAGE_LENGTH - 1] + "…"


class QuietMixin:
    """Part of WinUIBackend: quiet hours for notifications."""

    def _quiet_init(self):
        self._quiet_lock = threading.RLock()
        threading.Thread(target=self._quiet_loop, daemon=True).start()

    def _quiet_read(self):
        try:
            with open(HELD_FILE, encoding="utf-8") as file:
                data = json.load(file)
            return {"since": int(data["since"]), "held": [e for e in data["held"] if isinstance(e, dict)]}
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def _quiet_write(self, data):
        os.makedirs(os.path.dirname(HELD_FILE), exist_ok=True)
        with open(HELD_FILE + ".tmp", "w", encoding="utf-8") as file:
            json.dump(data, file)
        os.replace(HELD_FILE + ".tmp", HELD_FILE)

    def _quiet_hold(self, title, message, event):
        """Keep a message for the morning (on disk, so a restart at night loses nothing)."""
        if not getattr(self.config, "quiet_summary", True):
            return
        with self._quiet_lock:
            data = self._quiet_read() or {"since": int(time.time() * 1000), "held": []}
            data["held"] = [*data["held"], {"event": event or "", "title": str(title), "message": str(message)[:300]}][-KEEP_HELD:]
            self._quiet_write(data)

    def _quiet_loop(self):
        while not getattr(self, "_shutting_down", False):
            try:
                self._quiet_tick()
            except Exception as exc:
                debug_print(f"DEBUG: Quiet hours failed: {exc}")
            time.sleep(20)

    def _quiet_tick(self):
        """Quiet hours began: remember when. Ended (or switched off): send the summary."""
        with self._quiet_lock:
            data = self._quiet_read()
            if quiet_now(self.config):
                if data is None:
                    self._quiet_write({"since": int(time.time() * 1000), "held": []})
                return
            if data is None:
                return
            os.remove(HELD_FILE)  # before sending: a failure never repeats it every 20 seconds
        if data["held"] and getattr(self.config, "quiet_summary", True):
            self._quiet_send(data["held"], self._points_since(data["since"]))

    def _points_since(self, since):
        gained = 0
        for account, channel in self._points_channels():
            series, _events = self._read_points(account, channel)
            before = _value_at(series, since)
            if before is not None:
                gained += series[-1][1] - before
        return gained

    def _quiet_send(self, held, points):
        """One message per channel, with only what Settings sends there."""
        title = "While it was quiet"

        def text_for(channel):
            mine = [e for e in held if notify.wants(self.config, e["event"], channel)]
            return summary(mine, points) if mine else ""

        text = text_for("app")
        if text and getattr(self.config, "notifications", True):
            self.emit({"type": "notify", "title": title, "message": text})
        text = text_for("pwa")
        delivered = self._push(title, text) if text and webpush.devices() else 0
        if delivered and getattr(self.config, "notify_pwa_first", False):
            return
        for name, send in notify.channels(self.config):
            text = text_for(name.lower())
            if text:
                try:
                    send(title, text)
                except Exception as exc:
                    self._log(f"The morning summary didn't reach {name}: {type(exc).__name__}", "Notifications", "")
