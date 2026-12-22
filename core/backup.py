"""Full backups: one zip with everything needed to continue on another host.

A backup holds the settings, the queue, the Kick and Twitch sign-ins, points, drops and subs history
and the push devices. Chrome profiles and caches stay out: they are big and rebuilt by themselves.

Restoring swaps those files for the ones in the backup. The running app keeps them in memory, so
stage() only puts the zip ready and apply_staged() swaps the files at the next start.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import zipfile
from datetime import datetime, timezone

from utils.helpers import DATA_DIR

FORMAT = "streamdrop-backup"
VERSION = 1
MANIFEST = "streamdrop-backup.json"
FILES = ("config.json", "drop_history.json", "reward_history.json", "subscriptions.json", "kick_subs_state.json",
         "webpush_key.pem", "webpush_devices.json")  # quiet_held.json stays out: a restore would send an old night
FOLDERS = ("cookies", "twitch")
KEEP_AUTOMATIC = 7
MAX_UNPACKED = 2 * 1024 ** 3
# Paths and windows of one kind of install; a backup from the other kind doesn't change these.
LOCAL_SETTINGS = ("chromedriver_path", "extension_path", "hide_player", "mini_player", "close_to_tray")
_NAME = re.compile(r"[\w][\w .()+-]*\.zip")


def folder():
    """Where backups go: /backups in Docker (KDM_BACKUP_DIR), else next to the other data."""
    return os.environ.get("KDM_BACKUP_DIR") or os.path.join(DATA_DIR, "backups")


def _platform():
    return "windows" if sys.platform == "win32" and not os.environ.get("KDM_BACKUP_DIR") else "docker"


def on_host():
    """False when the container's /backups isn't mapped: backups then vanish with the container."""
    chosen = os.environ.get("KDM_BACKUP_DIR")
    return not chosen or os.path.ismount(chosen)


def path_of(name):
    """The full path of a backup by file name, or None for anything that isn't a file in the folder."""
    name = str(name or "")
    if not _NAME.fullmatch(name):
        return None
    path = os.path.join(folder(), name)
    return path if os.path.isfile(path) else None


def _wanted(name):
    """Only the app's own files, by a plain relative path."""
    parts = name.split("/")
    if "\\" in name or ":" in name or any(part in ("", ".", "..") for part in parts):
        return False
    return name in FILES or (len(parts) > 1 and parts[0] in FOLDERS)


def read_manifest(path):
    """The backup's manifest. Raises ValueError with a readable reason when it can't be used."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = json.loads(archive.read(MANIFEST))
            names = archive.namelist()
            size = sum(entry.file_size for entry in archive.infolist())
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        raise ValueError("That is not a StreamDrop Miner backup.") from None
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT or "config.json" not in names:
        raise ValueError("That is not a StreamDrop Miner backup.")
    if int(manifest.get("version") or 0) > VERSION:
        raise ValueError("This backup comes from a newer version; update this app first.")
    if size > MAX_UNPACKED:
        raise ValueError("That backup is too big.")
    return manifest


def create(kind="manual", app_version=""):
    """Write a backup and return its file name. kind: manual, auto or before-restore."""
    target = folder()
    os.makedirs(target, exist_ok=True)
    now = datetime.now()
    tail = "" if kind == "manual" else f"-{kind}"
    stem = f"streamdrop-backup-{now:%Y-%m-%d_%H%M%S}{tail}"
    name, count = f"{stem}.zip", 1
    while os.path.exists(os.path.join(target, name)):
        count += 1
        name = f"{stem}-{count}.zip"
    partial = os.path.join(target, name + ".tmp")
    try:
        with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(MANIFEST, json.dumps({
                "format": FORMAT, "version": VERSION, "kind": kind, "app_version": app_version, "platform": _platform(),
                "created_at": datetime.now(timezone.utc).isoformat()}))
            for file in FILES:
                if os.path.isfile(os.path.join(DATA_DIR, file)):
                    archive.write(os.path.join(DATA_DIR, file), file)
            for top in FOLDERS:
                for where, _dirs, files in os.walk(os.path.join(DATA_DIR, top)):
                    for file in files:
                        if file.endswith(".tmp"):
                            continue
                        full = os.path.join(where, file)
                        try:
                            archive.write(full, os.path.relpath(full, DATA_DIR).replace(os.sep, "/"))
                        except FileNotFoundError:
                            pass  # replaced while we were reading the folder
        os.replace(partial, os.path.join(target, name))
    finally:
        if os.path.exists(partial):
            os.remove(partial)
    return name


def listing():
    """The backups in the folder, newest first."""
    out = []
    try:
        names = os.listdir(folder())
    except OSError:
        return out
    for name in names:
        path = path_of(name)
        if not path:
            continue
        try:
            manifest = read_manifest(path)
            out.append({"name": name, "size": os.path.getsize(path), "created_at": manifest.get("created_at") or "",
                        "kind": manifest.get("kind") or "manual", "app_version": manifest.get("app_version") or ""})
        except (ValueError, OSError):
            continue
    return sorted(out, key=lambda b: b["created_at"], reverse=True)


def prune_automatic():
    """Keep the newest automatic backups; the ones you made yourself are never removed."""
    for old in [b for b in listing() if b["kind"] == "auto"][KEEP_AUTOMATIC:]:
        os.remove(os.path.join(folder(), old["name"]))


def _staged():
    return os.path.join(DATA_DIR, "restore-pending.zip")


def stage(path):
    """Put a checked backup ready for the next start."""
    read_manifest(path)
    partial = _staged() + ".tmp"
    shutil.copyfile(path, partial)
    os.replace(partial, _staged())


def _move_all(source, target):
    for name in (*FILES, *FOLDERS):
        if os.path.exists(os.path.join(source, name)):
            shutil.move(os.path.join(source, name), os.path.join(target, name))


def _keep_local_settings(config, path):
    try:
        with open(os.path.join(DATA_DIR, "config.json"), encoding="utf-8") as file:
            current = json.load(file)
    except (OSError, ValueError):
        current = {}
    for key in LOCAL_SETTINGS:
        config.pop(key, None)
        if key in current:
            config[key] = current[key]
    with open(path, "w", encoding="utf-8") as file:
        json.dump(config, file, indent=2)


def apply_staged():
    """Swap in a staged backup, before the app reads its files. Returns True when one was restored.

    The current files are set aside first and come back when anything goes wrong."""
    staged = _staged()
    fresh, old = os.path.join(DATA_DIR, "restore-new"), os.path.join(DATA_DIR, "restore-old")
    if os.path.isdir(old):  # stopped halfway last time: put the files from before back, then start over
        for name in os.listdir(old):
            current = os.path.join(DATA_DIR, name)
            shutil.rmtree(current) if os.path.isdir(current) else os.path.exists(current) and os.remove(current)
        _move_all(old, DATA_DIR)
        shutil.rmtree(old)
    shutil.rmtree(fresh, ignore_errors=True)
    if not os.path.isfile(staged):
        return False
    try:
        manifest = read_manifest(staged)
        os.makedirs(fresh)
        with zipfile.ZipFile(staged) as archive:
            for entry in archive.infolist():
                if not entry.is_dir() and _wanted(entry.filename):
                    archive.extract(entry, fresh)
        with open(os.path.join(fresh, "config.json"), encoding="utf-8") as file:
            config = json.load(file)
        if not isinstance(config, dict):
            raise ValueError("The backup's config.json can't be read.")
        if manifest.get("platform", "docker") != _platform():
            _keep_local_settings(config, os.path.join(fresh, "config.json"))
        os.makedirs(old)
        _move_all(DATA_DIR, old)
        try:
            _move_all(fresh, DATA_DIR)
        except OSError:
            for name in (*FILES, *FOLDERS):
                current = os.path.join(DATA_DIR, name)
                shutil.rmtree(current) if os.path.isdir(current) else os.path.exists(current) and os.remove(current)
            _move_all(old, DATA_DIR)
            raise
        os.makedirs(os.path.join(DATA_DIR, "cookies"), exist_ok=True)
        return True
    finally:
        # a bad backup isn't tried again at every start
        for leftover in (fresh, old):
            shutil.rmtree(leftover, ignore_errors=True)
        if os.path.exists(staged):
            os.remove(staged)
