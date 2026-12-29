"""Global settings, and accounts that go their own way."""
from __future__ import annotations

from core import account_settings
from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)


class OwnSettingsMixin:
    """Part of WinUIBackend: an account's own settings, and the questions after its first sign-in."""

    def _known_accounts(self):
        return [a.get("id") for a in self.config.accounts if a.get("id")] + [
            f"twitch:{a['login']}" for a in self._twitch_accounts() if a.get("login")]

    def own_settings_state(self):
        """What both apps need for the account picker in Settings."""
        rows = {}
        for account in self._known_accounts():
            mine = account_settings.own(self.config, account)
            rows[account] = {"own": sorted(mine), "values": account_settings.values(self.config, account),
                             "to_set_up": account_settings.waiting(self.config, account)}
        return rows

    def set_account_settings(self, payload):
        """{"id", "values": {setting: value}, "reset": [settings]}; {"set_up": true} answers the first questions."""
        payload = payload or {}
        account = str(payload.get("id") or "")
        with self._lock:
            if account not in self._known_accounts():
                return {"ok": False, "error": "This account isn't here anymore"}
            wanted = payload.get("values") if isinstance(payload.get("values"), dict) else {}
            reset = payload.get("reset") if isinstance(payload.get("reset"), list) else []
            if payload.get("reset") == "all":
                reset = list(account_settings.own(self.config, account))
            changed = account_settings.change(self.config, account, wanted, reset)
            started = bool(payload.get("set_up")) and account_settings.waiting(self.config, account)
            if started:
                self.config.accounts_to_set_up.remove(account)
            self.config.save()
            if account.startswith("twitch:"):
                login = account.split(":", 1)[1]
                if started:  # its miner runs before the import asks for it
                    self._twitch_settings_changed(login)
                else:
                    threading.Thread(target=self._twitch_settings_changed, args=(login,), daemon=True).start()
            else:
                if started or "kick_goal" in changed:
                    self._kick_drops_changed()
                if started or changed & {"kick_goal", "auto_claim_rewards"}:
                    self._farm_retry_at.pop(account, None)
                if self._account_games(account) and (started or "auto_add_games" in changed):
                    threading.Thread(target=self._auto_add_drops, daemon=True).start()
            return {"ok": True, **self.state()}

    def _twitch_settings_changed(self, login):
        self._twitch_sync_miners()
        miner = self._twitch_miners.get(login)
        if miner:
            miner.drops_changed()
        self._emit_state()
