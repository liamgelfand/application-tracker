"""Scheduled snapshots of the local dataset into a user-chosen folder.

Each backup is a zip with the same layout as the manual download (tracker.db
plus secret.key), written through SQLite's online backup API so a sync in
flight cannot tear it. Only files this module named itself are ever listed,
restored or pruned, so pointing it at a busy folder is safe.
"""
from __future__ import annotations

import logging
import re
import sqlite3
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import settings
from .settings_service import get_setting, set_setting

logger = logging.getLogger("tracker.backup")

DB_NAME = "tracker.db"
KEY_NAME = "secret.key"

ENABLED_KEY = "auto_backup_enabled"
FOLDER_KEY = "auto_backup_folder"
INTERVAL_KEY = "auto_backup_interval_hours"
KEEP_KEY = "auto_backup_keep"
LAST_AT_KEY = "auto_backup_last_at"
LAST_ERROR_KEY = "auto_backup_last_error"

MIN_INTERVAL_HOURS = 1
MAX_INTERVAL_HOURS = 24 * 30
DEFAULT_INTERVAL_HOURS = 24
MIN_KEEP = 1
MAX_KEEP = 100
DEFAULT_KEEP = 7

_NAME_RE = re.compile(r"^apptracker-auto-\d{8}-\d{6}\.zip$")

_run_lock = threading.Lock()


class BackupError(ValueError):
    """A problem the user can act on (bad folder, unusable backup file)."""


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class AutoBackupConfig:
    enabled: bool
    folder: str
    interval_hours: int
    keep: int


def _int_setting(db: Session, key: str, default: int, low: int, high: int) -> int:
    try:
        return max(low, min(high, int(get_setting(db, key) or default)))
    except ValueError:
        return default


def get_config(db: Session) -> AutoBackupConfig:
    return AutoBackupConfig(
        enabled=get_setting(db, ENABLED_KEY, "false") == "true",
        folder=get_setting(db, FOLDER_KEY, "") or "",
        interval_hours=_int_setting(
            db, INTERVAL_KEY, DEFAULT_INTERVAL_HOURS, MIN_INTERVAL_HOURS, MAX_INTERVAL_HOURS
        ),
        keep=_int_setting(db, KEEP_KEY, DEFAULT_KEEP, MIN_KEEP, MAX_KEEP),
    )


def validate_folder(raw: str) -> Path:
    """An absolute, creatable, writable directory other than the data dir."""
    text = (raw or "").strip()
    if not text:
        raise BackupError("Choose a folder for backups.")
    folder = Path(text).expanduser()
    if not folder.is_absolute():
        raise BackupError("Backup folder must be an absolute path.")
    folder = folder.resolve()
    if folder == settings.data_path.resolve():
        raise BackupError("Pick a folder other than the app's own data folder.")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".apptracker-write-test"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError as exc:
        raise BackupError(f"Cannot write to that folder: {exc.strerror or exc}") from exc
    return folder


def save_config(
    db: Session,
    *,
    enabled: bool | None = None,
    folder: str | None = None,
    interval_hours: int | None = None,
    keep: int | None = None,
) -> AutoBackupConfig:
    """Validate everything first, then persist, so a bad field saves nothing."""
    current = get_config(db)
    new_folder = current.folder if folder is None else str(validate_folder(folder))
    new_enabled = current.enabled if enabled is None else enabled
    if new_enabled and not new_folder:
        raise BackupError("Choose a folder before turning automatic backups on.")
    if interval_hours is not None and not (
        MIN_INTERVAL_HOURS <= interval_hours <= MAX_INTERVAL_HOURS
    ):
        raise BackupError(
            f"Interval must be between {MIN_INTERVAL_HOURS} and {MAX_INTERVAL_HOURS} hours."
        )
    if keep is not None and not MIN_KEEP <= keep <= MAX_KEEP:
        raise BackupError(f"Keep between {MIN_KEEP} and {MAX_KEEP} backups.")

    set_setting(db, FOLDER_KEY, new_folder)
    set_setting(db, ENABLED_KEY, "true" if new_enabled else "false")
    if interval_hours is not None:
        set_setting(db, INTERVAL_KEY, str(interval_hours))
    if keep is not None:
        set_setting(db, KEEP_KEY, str(keep))
    return get_config(db)


# ---------------------------------------------------------------------------
# Snapshots
# ---------------------------------------------------------------------------

def snapshot_database(destination: Path) -> None:
    """Consistent copy even with WAL journaling and an active sync in flight."""
    source = sqlite3.connect(str(settings.data_path / DB_NAME))
    try:
        target = sqlite3.connect(str(destination))
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()


def list_backups(folder: str) -> list[dict]:
    """Newest first. Missing or unreadable folders are simply empty."""
    if not folder:
        return []
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return []
    out: list[dict] = []
    for path in entries:
        if not _NAME_RE.match(path.name) or not path.is_file():
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        out.append(
            {
                "name": path.name,
                "size_bytes": stat.st_size,
                "created_at": datetime.fromtimestamp(
                    stat.st_mtime, timezone.utc
                ).isoformat(),
            }
        )
    out.sort(key=lambda b: b["name"], reverse=True)
    return out


def resolve_backup(folder: str, name: str) -> Path:
    """Map a listed name to its file; anything else (paths, odd names) is refused."""
    if not folder or not _NAME_RE.match(name or ""):
        raise BackupError("Unknown backup.")
    path = Path(folder) / name
    if not path.is_file():
        raise BackupError("That backup no longer exists.")
    return path


def _prune(folder: Path, keep: int) -> None:
    for old in list_backups(str(folder))[keep:]:
        try:
            (folder / old["name"]).unlink()
        except OSError as exc:
            logger.warning("Could not prune %s: %s", old["name"], exc)


def run_backup(db: Session) -> dict:
    """Write one backup now and record the outcome. Raises BackupError on failure."""
    config = get_config(db)
    if not _run_lock.acquire(blocking=False):
        raise BackupError("A backup is already running.")
    try:
        try:
            folder = validate_folder(config.folder)
            stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
            final = folder / f"apptracker-auto-{stamp}.zip"
            partial = final.with_suffix(".zip.part")
            with tempfile.TemporaryDirectory() as tmp:
                copy = Path(tmp) / DB_NAME
                snapshot_database(copy)
                with zipfile.ZipFile(partial, "w", zipfile.ZIP_DEFLATED) as archive:
                    archive.write(copy, DB_NAME)
                    if settings.secret_key_file.exists():
                        archive.write(settings.secret_key_file, KEY_NAME)
            partial.replace(final)
            _prune(folder, config.keep)
        except (OSError, sqlite3.Error, BackupError) as exc:
            message = str(exc) or exc.__class__.__name__
            set_setting(db, LAST_ERROR_KEY, message)
            logger.warning("Automatic backup failed: %s", message)
            raise BackupError(message) from exc
        set_setting(db, LAST_AT_KEY, datetime.now(timezone.utc).isoformat())
        set_setting(db, LAST_ERROR_KEY, "")
        return {"name": final.name}
    finally:
        _run_lock.release()


def run_scheduled_backup() -> None:
    """Scheduler entry point; failures are recorded, never raised."""
    from ..db import SessionLocal

    db = SessionLocal()
    try:
        if get_config(db).enabled:
            try:
                run_backup(db)
            except BackupError:
                pass  # already stored as the last error
    finally:
        db.close()


def status(db: Session) -> dict:
    config = get_config(db)
    return {
        "enabled": config.enabled,
        "folder": config.folder,
        "interval_hours": config.interval_hours,
        "keep": config.keep,
        "last_backup_at": get_setting(db, LAST_AT_KEY) or None,
        "last_error": get_setting(db, LAST_ERROR_KEY) or None,
        "backups": list_backups(config.folder),
    }


# ---------------------------------------------------------------------------
# Restore validation
# ---------------------------------------------------------------------------

def check_restorable_db(path: Path) -> None:
    """Raise BackupError unless `path` is an AppTracker DB this build can open.

    Databases at an older revision are fine (startup upgrades them); one from a
    newer build, or with an unknown revision, would be corrupted by a downgrade.
    """
    from alembic.script import ScriptDirectory

    from ..db import alembic_config

    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise BackupError("Backup database failed its integrity check.")
            tables = {
                r[0]
                for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            revisions = (
                [r[0] for r in conn.execute("SELECT version_num FROM alembic_version")]
                if "alembic_version" in tables
                else []
            )
        finally:
            conn.close()
    except sqlite3.DatabaseError:
        raise BackupError("Backup database is unreadable.") from None

    if "applications" not in tables:
        raise BackupError("Backup does not look like AppTracker data.")
    # No revision row means a pre-Alembic database, which startup adopts.
    if revisions:
        script = ScriptDirectory.from_config(alembic_config())
        known = {rev.revision for rev in script.walk_revisions()}
        for revision in revisions:
            if revision not in known:
                raise BackupError(
                    f"Backup was made by a newer version (schema {revision}). "
                    "Update AppTracker before restoring it."
                )
