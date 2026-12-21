"""Backup commands: make, list, delete and restore full backups, and the automatic ones."""
from __future__ import annotations

import base64
import binascii
import tempfile

from core import backup
from core.service.common import *  # noqa: F401,F403  (imports and constants shared by the backend)

AUTO_BACKUP_SECONDS = {"day": 24 * 3600, "week": 7 * 24 * 3600}


class BackupsMixin:
    """Part of WinUIBackend: full backups (core.backup)."""

    restart = None  # the host sets this: restarts the app so a restore takes effect

    def _backups_init(self):
        threading.Thread(target=self._backup_loop, daemon=True).start()

    def _make_backup(self, kind):
        with self._lock:
            self.config.save()
        return backup.create(kind, os.environ.get("KDM_VERSION", ""))

    def backup_list(self, _payload=None):
        return {"ok": True, "folder": backup.folder(), "on_host": backup.on_host(), "backups": backup.listing()}

    def backup_create(self, _payload=None):
        try:
            name = self._make_backup("manual")
        except OSError as exc:
            return {"ok": False, "error": f"Couldn't write to {backup.folder()}: {exc.strerror or exc}"}
        self._log(f"Backup made: {name}", "Settings", "")
        return {**self.backup_list(), "name": name}

    def backup_delete(self, payload):
        path = backup.path_of((payload or {}).get("name"))
        if not path:
            return {"ok": False, "error": "That backup isn't there anymore."}
        try:
            backup.read_manifest(path)  # never delete someone's other zip
            os.remove(path)
        except ValueError as exc:
            return {"ok": False, "error": str(exc)}
        except OSError as exc:
            return {"ok": False, "error": f"Couldn't delete it: {exc.strerror or exc}"}
        return self.backup_list()

    def backup_restore(self, payload):
        """Restore a backup from the folder ("name"), a file ("path", Windows app) or an upload ("zip_b64"), then restart."""
        payload = payload or {}
        if not self.restart:
            return {"ok": False, "error": "Restoring isn't available here."}
        upload = None
        try:
            if payload.get("zip_b64"):
                handle, upload = tempfile.mkstemp(suffix=".zip")
                with os.fdopen(handle, "wb") as file:
                    file.write(base64.b64decode(payload["zip_b64"], validate=True))
                path = upload
            elif payload.get("path"):
                path = str(payload["path"])
            else:
                path = backup.path_of(payload.get("name"))
                if not path:
                    return {"ok": False, "error": "That backup isn't there anymore."}
            backup.read_manifest(path)
            self._make_backup("before-restore")  # so a wrong pick can be undone
            backup.stage(path)
        except (ValueError, binascii.Error) as exc:
            return {"ok": False, "error": str(exc) if type(exc) is ValueError else "That file couldn't be read."}
        except OSError as exc:
            return {"ok": False, "error": f"Couldn't restore: {exc.strerror or exc}"}
        finally:
            if upload and os.path.exists(upload):
                os.remove(upload)
        self._log("Restoring a backup: restarting", "Settings", "")
        self.restart()
        return {"ok": True, "restarting": True}

    def _auto_backup_due(self, now=None):
        every = AUTO_BACKUP_SECONDS.get(getattr(self.config, "auto_backup", "off"))
        if not every:
            return False
        last = next((b["created_at"] for b in backup.listing() if b["kind"] == "auto"), "")
        try:
            age = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(last)).total_seconds()
        except ValueError:
            return True
        return age >= every

    def _backup_loop(self):
        time.sleep(60)
        failed = ""
        while self._running:
            try:
                if self._auto_backup_due():
                    name = self._make_backup("auto")
                    backup.prune_automatic()
                    self._log(f"Automatic backup made: {name}", "Settings", "")
                failed = ""
            except Exception as exc:
                if str(exc) != failed:  # say it once, not every round
                    failed = str(exc)
                    self._log(f"Automatic backup failed: {exc}", "Settings", "")
            time.sleep(600)
