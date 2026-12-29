"""Drops claimed on your accounts, newest first: the Drops tab on the Rewards page."""

from .common import *  # noqa: F401,F403

DROP_HISTORY_FILE = os.path.join(DATA_DIR, "drop_history.json")
DROP_HISTORY_LIMIT = 5000
SAME_CLAIM_SECONDS = 10 * 60  # Twitch's time and ours for one claim are never further apart


def claimed_rewards(progress):
    """(campaign, reward) for every reward Kick reports as claimed in a progress list."""
    found = []
    for campaign in progress or []:
        if not isinstance(campaign, dict) or not campaign.get("id"):
            continue
        for reward in campaign.get("rewards") or []:
            if isinstance(reward, dict) and reward.get("id") and reward.get("claimed"):
                found.append((campaign, reward))
    return found


def _seconds(text):
    try:
        at = datetime.fromisoformat(str(text or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).timestamp()


def _base_key(entry):
    """Twitch rows are twitch|login|reward, plus |time for a reward you got again."""
    key = str(entry.get("key") or "")
    return "|".join(key.split("|")[:3]) if key.startswith("twitch|") else key


def _pair_claims(rows, entries):
    """[(entry, its saved row or None)]: Twitch gives out the same reward more than once, sometimes twice in a
    row, so every saved row stands for one claim. The same time goes first, then the closest one."""
    if entries[0].get("platform") != "twitch":
        return [(e, rows[0] if rows else None) for e in entries]
    free, found = list(rows), {}
    options = []
    for i, e in enumerate(entries):
        at = _seconds(e.get("claimed_at"))
        for row in rows:
            saved = _seconds(row.get("claimed_at"))
            apart = SAME_CLAIM_SECONDS if at is None or saved is None else abs(at - saved)
            if apart <= SAME_CLAIM_SECONDS:
                options.append((apart, i, row))
    for _apart, i, row in sorted(options, key=lambda o: o[:2]):
        if i not in found and any(row is r for r in free):
            found[i] = row
            free = [r for r in free if r is not row]
    return [(e, found.get(i)) for i, e in enumerate(entries)]


def _without_log_doubles(rows):
    """The old Twitch miner's log and Twitch itself both tell about one claim. The log's row has no picture and
    game, so it goes when Twitch's row for the same reward and time is there (Twitch lists every claim itself).
    The log has the drop's name too, and puts the rewards of one drop together: "Hat, Hoodie"."""
    def fold(text):
        return " ".join(str(text or "").casefold().split())

    full = {}
    for row in rows:
        if row.get("platform") == "twitch" and row.get("image"):
            for name in {fold(row.get("reward")), fold(row.get("campaign"))} - {""}:
                full.setdefault((row.get("account_id"), name), []).append(_seconds(row.get("claimed_at")))

    def told(row, name):
        at = _seconds(row.get("claimed_at"))
        return at is not None and any(t is not None and abs(t - at) <= SAME_CLAIM_SECONDS
                                      for t in full.get((row.get("account_id"), fold(name))) or [])

    kept = []
    for row in rows:
        if row.get("platform") == "twitch" and not row.get("image") and not row.get("game"):
            parts = [x for x in str(row.get("reward") or "").split(", ") if x.strip()]
            if told(row, row.get("reward")) or told(row, row.get("campaign")) or parts and all(told(row, x) for x in parts):
                continue
        kept.append(row)
    return kept


class DropHistoryMixin:
    # file layout: {"drops": [entry, ...newest first], "filled": [account ids already filled in once]}

    def _load_drop_history(self):
        self._drop_history, self._drop_history_filled = [], set()
        try:
            if os.path.exists(DROP_HISTORY_FILE):
                with open(DROP_HISTORY_FILE, "r", encoding="utf-8") as file:
                    data = json.load(file)
                if isinstance(data, dict):
                    self._drop_history = [e for e in data.get("drops") or [] if isinstance(e, dict)][:DROP_HISTORY_LIMIT]
                    self._drop_history = _without_log_doubles(self._drop_history)
                    self._drop_history_filled = {str(a) for a in data.get("filled") or []}
        except Exception as exc:
            debug_print(f"DEBUG: Could not read drop history: {exc}")

    def _save_drop_history(self):
        try:
            os.makedirs(os.path.dirname(DROP_HISTORY_FILE), exist_ok=True)
            temp_file = DROP_HISTORY_FILE + ".tmp"
            with open(temp_file, "w", encoding="utf-8") as file:
                json.dump({"drops": self._drop_history, "filled": sorted(self._drop_history_filled)}, file, indent=1)
            os.replace(temp_file, DROP_HISTORY_FILE)
        except Exception as exc:
            debug_print(f"DEBUG: Could not save drop history: {exc}")

    def _drop_details(self, campaign):
        """Campaign name, game and game image, from Kick's progress or else the queued drop."""
        category = campaign.get("category") if isinstance(campaign.get("category"), dict) else {}
        item = next((i for i in self.config.items if i.get("campaign_id") == campaign.get("id")), None) or {}
        return (campaign.get("name") or item.get("campaign_name") or "",
                category.get("name") or campaign.get("game") or item.get("game") or "",
                category.get("image_url") or item.get("game_image") or "")

    def _record_drops(self, account_id, pairs, by_miner=False):
        """Add claimed rewards once each. Returns how many were new.

        by_miner: the miner claimed them just now. Rewards seen during an account's first fill-in
        were claimed before the history existed, so they get no date.
        """
        added, dated = [], 0
        with self._lock:
            known = {entry.get("key"): entry for entry in self._drop_history}
            first_fill = not by_miner and str(account_id or "") not in self._drop_history_filled
            now = datetime.now(timezone.utc).isoformat()
            for campaign, reward in pairs:
                key = f"kick|{account_id or ''}|{campaign.get('id')}|{reward.get('id')}"
                if key in known:
                    # entries saved before the campaign dates were kept get them now
                    old = known[key]
                    if old is not None and not old.get("campaign_ends_at") and campaign.get("ends_at"):
                        old.update(campaign_starts_at=campaign.get("starts_at") or "", campaign_ends_at=campaign["ends_at"])
                        dated += 1
                    continue
                name, game, game_image = self._drop_details(campaign)
                added.append({
                    "key": key,
                    "platform": "kick",
                    "account_id": account_id or "",
                    "account": self._account_name(account_id),
                    "reward": reward.get("name") or "Reward",
                    "image": reward.get("image_url") or reward.get("image") or "",
                    "campaign_id": campaign.get("id"),
                    "campaign": name,
                    "game": game,
                    "game_image": game_image,
                    "claimed_at": "" if first_fill else now,
                    # Kick keeps no claim time; an undated drop was claimed during this campaign
                    "campaign_starts_at": campaign.get("starts_at") or "",
                    "campaign_ends_at": campaign.get("ends_at") or "",
                    "by_miner": bool(by_miner),
                })
                known[key] = added[-1]
            if not by_miner:
                self._drop_history_filled.add(str(account_id or ""))
            if added or dated:
                self._drop_history = sorted(added + self._drop_history, key=self._drop_sort_key, reverse=True)[:DROP_HISTORY_LIMIT]
            self._save_drop_history()
            history = list(self._drop_history)
        if added or dated:
            try:
                self.emit({"type": "drop_history", "history": history})
            except Exception:
                pass
        return len(added)

    def _add_drop_entries(self, entries):
        """Add ready-made entries (Twitch, imports) once each by key. Returns how many were new."""
        with self._lock:
            known = {}
            for row in self._drop_history:
                known.setdefault(_base_key(row), []).append(row)
            keys = {row.get("key") for row in self._drop_history}
            claims = {}
            for e in entries:
                if e.get("key"):
                    claims.setdefault(_base_key(e), []).append(e)
            added, again = [], []
            for base, group in claims.items():
                for e, old in _pair_claims(known.get(base) or [], group):
                    if old is not None:
                        again.append((old, e))
                        continue
                    key, n = e["key"], 1
                    while key in keys:
                        if e.get("platform") != "twitch":
                            break
                        key = f"{base}|{e.get('claimed_at') or ''}" + (f"|{n}" if n > 1 else "")
                        n += 1
                    if key in keys:
                        continue  # the same entry twice in one list
                    keys.add(key)
                    added.append(dict(e, key=key))
            # A row saved bare (Twitch lists old claims with only a short name) gets the full details later.
            improved = False
            for old, e in again:
                bare = not old.get("campaign_id") and e.get("campaign_id")
                for field, value in e.items():
                    if field in ("key", "claimed_at", "by_miner") or not value:
                        continue
                    if not old.get(field) or field == "count" or (bare and field in ("reward", "campaign", "image", "game", "game_image",
                                                                  "campaign_id", "campaign_starts_at", "campaign_ends_at")):
                        if old.get(field) != value:
                            old[field] = value
                            improved = True
            if improved and not added:
                self._save_drop_history()
            if added:
                self._drop_history = sorted(_without_log_doubles(added + self._drop_history), key=self._drop_sort_key,
                                            reverse=True)[:DROP_HISTORY_LIMIT]
                self._save_drop_history()
            history = list(self._drop_history)
        if added or improved:
            try:
                self.emit({"type": "drop_history", "history": history})
            except Exception:
                pass
        return len(added)

    @staticmethod
    def _drop_sort_key(entry):
        """Newest first: the claim time, or for older drops the end of their campaign (never later than now)."""
        if entry.get("claimed_at"):
            return entry["claimed_at"]
        end = entry.get("campaign_ends_at") or ""
        now = datetime.now(timezone.utc).isoformat()
        return min(end, now) if end else ""

    def drop_history(self, _payload=None):
        with self._lock:
            return {"ok": True, "history": list(self._drop_history)}

    def _fill_drop_history(self):
        """Read every account's claimed drops from Kick once per start (API only, never Chrome)."""
        with self._lock:
            account_ids = [a.get("id") for a in self.config.accounts if a.get("id")]
        for account_id in account_ids:
            try:
                status, payload = kick_api_request(DROPS_PROGRESS_URL, account_id=account_id, auth=True)
                progress = payload.get("data") if 200 <= status < 300 and isinstance(payload, dict) else None
                if isinstance(progress, list):
                    added = self._record_drops(account_id, claimed_rewards(progress))
                    if added:
                        self._log(f"Drop history: added {added} claimed drop(s) for {self._account_name(account_id)}", "Drops", "")
            except Exception as exc:
                debug_print(f"DEBUG: Drop history fill failed: {exc}")
