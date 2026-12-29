"""Settings an account has for itself: everything else follows the global settings.

An account's own settings are in config.account_settings as {account: {setting: value}}, with the Kick account's id
or twitch:<login> as the account. OPTIONS lists what can be set; both apps draw their pages from it.
"""
from __future__ import annotations

from core.config import _game_names, _logins, _texts

# "type": goal (one of the choices), games, channels, texts (lists), channel (one name) or switch.
# "step": where the questions after a first sign-in ask it.
OPTIONS = {
    "kick": [
        {"key": "kick_goal", "type": "goal", "label": "What matters most?", "step": 1, "choices": [
            {"key": "both", "label": "Drops and cases", "note": "Cases when no drop needs watching"},
            {"key": "drops", "label": "Only drops", "note": "Rests when they're done"},
            {"key": "cases", "label": "Only cases", "note": "Its queue waits"}]},
        {"key": "auto_add_games", "type": "games", "label": "Games to farm by themselves", "step": 1,
         "hint": "New drops of these games join this account's queue"},
        {"key": "auto_claim_rewards", "type": "switch", "label": "Claim reward cases", "step": 2},
        {"key": "farm_channel", "type": "channel", "label": "Channel to watch for them", "step": 2,
         "hint": "Empty: the top live stream"}],
    "twitch": [
        {"key": "twitch_drops_mode", "type": "goal", "label": "What matters most?", "step": 1, "choices": [
            {"key": "followed", "label": "Points", "note": "Your channels first"},
            {"key": "auto", "label": "Both", "note": "A bit of each"},
            {"key": "all", "label": "Drops", "note": "As many as possible"},
            {"key": "games", "label": "Only my games", "note": "Rests when there are no drops"},
            {"key": "off", "label": "No drops", "note": "Points only"}]},
        {"key": "twitch_games", "type": "games", "label": "Games to farm by themselves", "step": 1, "hint": ""},
        {"key": "twitch_favourites", "type": "channels", "label": "Favourite channels", "step": 0,
         "hint": "Watched for points before the others"},
        {"key": "twitch_points", "type": "switch", "label": "Collect channel points", "step": 2,
         "hint": "On every channel it follows"},
        {"key": "twitch_bonus_chests", "type": "switch", "label": "Claim bonus chests and moments", "step": 2, "hint": ""},
        {"key": "twitch_follow_raids", "type": "switch", "label": "Follow raids", "step": 2, "hint": ""},
        {"key": "twitch_watch_streaks", "type": "switch", "label": "Keep watch streaks", "step": 2,
         "hint": "Watches new streams first"},
        {"key": "twitch_chat", "type": "switch", "label": "Sit in chat of live channels", "step": 2,
         "hint": "Only types when you reply"},
        {"key": "twitch_predictions", "type": "switch", "label": "Predictions", "step": 2, "hint": "Bets your points"},
        {"key": "twitch_community_goals", "type": "switch", "label": "Give to community goals", "step": 2,
         "hint": "Spends your points"},
        {"key": "twitch_words", "type": "texts", "label": "Words to tell me about", "step": 0, "hint": ""},
        {"key": "twitch_danger_words", "type": "texts", "label": "Danger words", "step": 0, "hint": "Emergency alert"}],
}
for _options in OPTIONS.values():
    for _option in _options:
        _option.setdefault("hint", "")

# what matters most on Twitch: drops, all, followed only, games only
TWITCH_DROP_MODES = {"off": (False, False, False, False), "followed": (True, False, True, False), "auto": (True, False, False, False),
                     "all": (True, True, False, False), "games": (True, False, False, True)}
MODE_KEYS = ("twitch_drops", "twitch_drops_all", "twitch_drops_followed_only", "twitch_drops_games_only")


def platform_of(account):
    return "twitch" if str(account).startswith("twitch:") else "kick"


def own(config, account):
    """What this account has set for itself."""
    table = getattr(config, "account_settings", None)
    mine = table.get(account) if isinstance(table, dict) else None
    return mine if isinstance(mine, dict) else {}


def waiting(config, account):
    """Just added, and nobody chose yet how it should work: it does nothing until then."""
    ids = getattr(config, "accounts_to_set_up", None)
    return isinstance(ids, list) and account in ids


def forget(config, account):
    table = getattr(config, "account_settings", None)
    if isinstance(table, dict):
        table.pop(account, None)
    ids = getattr(config, "accounts_to_set_up", None)
    if isinstance(ids, list) and account in ids:
        ids.remove(account)


def global_values(config, platform):
    """The global settings, named as in OPTIONS."""
    if platform == "twitch":
        from core.twitch.miner import drops_mode
        values = {o["key"]: getattr(config, o["key"], True) for o in OPTIONS["twitch"]}
        for option in OPTIONS["twitch"]:
            if option["type"] in ("games", "channels", "texts"):
                values[option["key"]] = list(getattr(config, option["key"], None) or [])
        values["twitch_community_goals"] = bool(getattr(config, "twitch_community_goals", False))
        values["twitch_drops_mode"] = drops_mode({k: getattr(config, k, k == "twitch_drops") for k in MODE_KEYS})
        return values
    claim = bool(getattr(config, "auto_claim_rewards", True))
    cases = claim and bool(getattr(config, "farm_reward_cases", True))
    return {"kick_goal": "cases" if not getattr(config, "kick_drops", True) else "both" if cases else "drops",
            "auto_add_games": list(getattr(config, "auto_add_games", None) or []),
            "auto_claim_rewards": claim, "farm_channel": getattr(config, "farm_channel", "") or ""}


def values(config, account):
    """The settings that count for this account: its own, and the global ones for the rest."""
    platform = platform_of(account)
    return {**global_values(config, platform), **own(config, account)}


def clean(platform, key, value):
    """A value as it's kept, or None when this isn't a setting an account can have."""
    option = next((o for o in OPTIONS[platform] if o["key"] == key), None)
    if option is None:
        return None
    kind = option["type"]
    if kind == "goal":
        return value if value in {c["key"] for c in option["choices"]} else None
    if kind == "switch":
        return bool(value)
    if kind == "channel":
        from core.service.common import normalize_channel_url
        return normalize_channel_url(value) or ""
    if not isinstance(value, list):
        return None
    if kind == "channels":
        return _logins(value)
    return _game_names(_texts(value))[:30] if kind == "games" else _texts(value)


def change(config, account, wanted=None, reset=()):
    """Set or reset an account's own settings (the caller saves). Returns the names of what changed."""
    platform = platform_of(account)
    before = dict(own(config, account))
    mine = dict(before)
    was = values(config, account)
    for key in reset or ():
        mine.pop(key, None)
    new = {k: v for k, v in ((k, clean(platform, k, v)) for k, v in (wanted or {}).items()) if v is not None}
    mine.update(new)
    # Only drops of its games: it rests in between, so no points. Leaving that brings the points back.
    mode = mine.get("twitch_drops_mode", global_values(config, platform).get("twitch_drops_mode"))
    if platform == "twitch" and "twitch_points" not in new and mode != was["twitch_drops_mode"]:
        if mode == "games" and "twitch_drops_mode" in mine:
            mine["twitch_points"] = False
        elif was["twitch_drops_mode"] == "games":
            mine.pop("twitch_points", None)
    # Watching for cases needs claiming them.
    if new.get("kick_goal") in ("both", "cases") and "auto_claim_rewards" not in new:
        mine.pop("auto_claim_rewards", None)
        if not global_values(config, platform)["auto_claim_rewards"]:
            mine["auto_claim_rewards"] = True
    if not isinstance(getattr(config, "account_settings", None), dict):
        config.account_settings = {}
    if mine:
        config.account_settings[account] = mine
    else:
        config.account_settings.pop(account, None)
    return {k for k in {*before, *mine} if before.get(k) != mine.get(k)}


def read_table(value):
    """config.json's account_settings, without anything that isn't a setting."""
    out = {}
    for account, mine in value.items() if isinstance(value, dict) else ():
        kept = {k: v for k, v in ((k, clean(platform_of(account), k, v)) for k, v in mine.items()) if v is not None} \
            if isinstance(mine, dict) else {}
        if kept:
            out[str(account)] = kept
    return out
