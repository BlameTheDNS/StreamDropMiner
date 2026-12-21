"""Full backups: what goes in, and restoring at the next start."""
import base64
import json
import os
import tempfile
import threading
import types
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from unittest import mock

from core import backup
from core.service.backups import BackupsMixin


class BackupCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.data, self.out = os.path.join(temp.name, "data"), os.path.join(temp.name, "backups")
        os.makedirs(self.data)
        for patch in (mock.patch.object(backup, "DATA_DIR", self.data),
                      mock.patch.dict(os.environ, {"KDM_BACKUP_DIR": self.out})):
            patch.start()
            self.addCleanup(patch.stop)
        self.write("config.json", '{"mute": true}')
        self.write("cookies/accounts/a/kick.json", "[1]")
        self.write("twitch/accounts/me.json", '{"token": "t"}')
        self.write("chrome_data/big.bin", "x")

    def write(self, name, text):
        path = os.path.join(self.data, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as file:
            file.write(text)

    def read(self, name):
        with open(os.path.join(self.data, *name.split("/")), encoding="utf-8") as file:
            return file.read()

    def exists(self, name):
        return os.path.exists(os.path.join(self.data, *name.split("/")))

    def make_zip(self, entries, version=1):
        path = os.path.join(self.data, "made.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(backup.MANIFEST, json.dumps({"format": backup.FORMAT, "version": version}))
            for name, text in entries.items():
                archive.writestr(name, text)
        return path


class BackupTests(BackupCase):
    def test_round_trip_replaces_everything(self):
        name = backup.create()
        with zipfile.ZipFile(backup.path_of(name)) as archive:
            self.assertNotIn("chrome_data/big.bin", archive.namelist())
        self.write("config.json", '{"mute": false}')
        self.write("cookies/accounts/b/kick.json", "[2]")
        self.write("drop_history.json", "[]")
        backup.stage(backup.path_of(name))
        self.assertEqual(self.read("config.json"), '{"mute": false}')  # nothing changes before the restart
        self.assertTrue(backup.apply_staged())
        self.assertEqual(self.read("config.json"), '{"mute": true}')
        self.assertEqual(self.read("twitch/accounts/me.json"), '{"token": "t"}')
        self.assertFalse(self.exists("cookies/accounts/b/kick.json"))
        self.assertFalse(self.exists("drop_history.json"))
        self.assertTrue(self.exists("chrome_data/big.bin"))
        self.assertFalse(backup.apply_staged())  # only once

    def test_only_own_files_are_unpacked(self):
        path = self.make_zip({"config.json": "{}", "../evil.txt": "x", "cookies/../../evil.txt": "x", "other.txt": "x"})
        backup.stage(path)
        self.assertTrue(backup.apply_staged())
        self.assertFalse(self.exists("other.txt"))
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.data), "evil.txt")))

    def test_other_platform_keeps_local_settings(self):
        self.write("config.json", '{"mute": true, "hide_player": true}')
        path = os.path.join(self.data, "win.zip")
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(backup.MANIFEST, json.dumps({"format": backup.FORMAT, "version": 1, "platform": "windows"}))
            archive.writestr("config.json", '{"mute": false, "hide_player": false, "chromedriver_path": "C:/x.exe"}')
        backup.stage(path)
        self.assertTrue(backup.apply_staged())
        self.assertEqual(json.loads(self.read("config.json")), {"mute": False, "hide_player": True})

    def test_refuses_other_files(self):
        self.write("some.zip", "no zip")
        for path in (os.path.join(self.data, "some.zip"), self.make_zip({"config.json": "{}"}, version=99), self.make_zip({})):
            with self.assertRaises(ValueError):
                backup.stage(path)

    def test_broken_config_keeps_the_current_data(self):
        backup.stage(self.make_zip({"config.json": "{oops"}))
        with self.assertRaises(ValueError):
            backup.apply_staged()
        self.assertEqual(self.read("config.json"), '{"mute": true}')
        self.assertFalse(backup.apply_staged())

    def test_failed_swap_puts_the_old_files_back(self):
        backup.stage(self.make_zip({"config.json": "{}"}))
        real, calls = backup._move_all, []

        def failing(source, target):
            calls.append(source)
            if len(calls) == 2:
                raise OSError("disk full")
            return real(source, target)

        with mock.patch.object(backup, "_move_all", failing), self.assertRaises(OSError):
            backup.apply_staged()
        self.assertEqual(self.read("config.json"), '{"mute": true}')
        self.assertEqual(self.read("cookies/accounts/a/kick.json"), "[1]")

    def test_stopped_halfway_starts_over(self):
        backup.stage(self.make_zip({"config.json": '{"new": 1}'}))
        os.makedirs(os.path.join(self.data, "restore-old"))
        os.replace(os.path.join(self.data, "config.json"), os.path.join(self.data, "restore-old", "config.json"))
        self.assertTrue(backup.apply_staged())
        self.assertEqual(self.read("config.json"), '{"new": 1}')

    def test_names_stay_in_the_folder(self):
        backup.create()
        for name in ("../data/config.json", "/etc/passwd", "..", "", None, "a/b.zip"):
            self.assertIsNone(backup.path_of(name))

    def test_prune_keeps_manual_ones(self):
        manual = backup.create()
        for _ in range(backup.KEEP_AUTOMATIC + 2):
            backup.create("auto")
        backup.prune_automatic()
        left = backup.listing()
        self.assertEqual(sum(b["kind"] == "auto" for b in left), backup.KEEP_AUTOMATIC)
        self.assertIn(manual, [b["name"] for b in left])


class BackupCommandTests(BackupCase):
    def setUp(self):
        super().setUp()
        self.app = BackupsMixin()
        self.app._lock = threading.RLock()
        self.app._log = lambda *args: None
        self.app.config = types.SimpleNamespace(save=lambda: None, auto_backup="off")
        self.restarts = []
        self.app.restart = lambda: self.restarts.append(1)

    def test_restore_saves_the_current_data_first(self):
        name = self.app.backup_create()["name"]
        self.assertTrue(self.app.backup_restore({"name": name})["ok"])
        self.assertEqual(self.restarts, [1])
        self.assertIn("before-restore", [b["kind"] for b in backup.listing()])

    def test_restore_from_an_upload(self):
        with open(self.make_zip({"config.json": "{}"}), "rb") as file:
            data = base64.b64encode(file.read()).decode()
        self.assertTrue(self.app.backup_restore({"zip_b64": data})["ok"])
        for bad in ("bm90IGEgemlw", "%%%"):
            self.assertFalse(self.app.backup_restore({"zip_b64": bad})["ok"])
        self.assertEqual(self.restarts, [1])

    def test_delete_leaves_other_zips_alone(self):
        name = self.app.backup_create()["name"]
        with zipfile.ZipFile(os.path.join(self.out, "photos.zip"), "w") as archive:
            archive.writestr("a.txt", "a")
        self.assertFalse(self.app.backup_delete({"name": "photos.zip"})["ok"])
        self.assertTrue(os.path.exists(os.path.join(self.out, "photos.zip")))
        self.assertEqual(self.app.backup_delete({"name": name})["backups"], [])

    def test_automatic_only_when_due(self):
        self.assertFalse(self.app._auto_backup_due())
        self.app.config.auto_backup = "day"
        self.assertTrue(self.app._auto_backup_due())
        backup.create("auto")
        self.assertFalse(self.app._auto_backup_due())
        self.assertTrue(self.app._auto_backup_due(datetime.now(timezone.utc) + timedelta(hours=25)))


if __name__ == "__main__":
    unittest.main()
