"""Download and restore the whole local dataset as a single zip.

The encryption key lives alongside the database and cannot be regenerated: if
it is lost, every stored API key and mailbox password becomes unreadable. Both
files therefore travel together.
"""
from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import settings
from ..core.security import reset_cipher
from ..db import engine, get_db, init_db
from ..schemas import MessageOut
from ..scheduler import schedule_auto_backup
from ..services import auto_backup, sync_lock
from ..services.email import idle

router = APIRouter(prefix="/api/backup", tags=["backup"])

DB_NAME = "tracker.db"
KEY_NAME = "secret.key"
_MAX_UPLOAD_BYTES = 200 * 1024 * 1024
_LIVE_FILES = (DB_NAME, f"{DB_NAME}-wal", f"{DB_NAME}-shm", KEY_NAME)


@router.get("")
def download_backup() -> Response:
    with tempfile.TemporaryDirectory() as tmp:
        db_copy = Path(tmp) / DB_NAME
        auto_backup.snapshot_database(db_copy)

        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(db_copy, DB_NAME)
            key_file = settings.secret_key_file
            if key_file.exists():
                archive.write(key_file, KEY_NAME)
            archive.writestr(
                "README.txt",
                "AppTracker backup\n\n"
                f"Created: {datetime.now(timezone.utc).isoformat()}\n"
                f"{DB_NAME}  your applications, emails and settings\n"
                f"{KEY_NAME}  decrypts stored API keys and mailbox passwords\n\n"
                "Restore from Settings -> Backup. Keep this file private.\n",
            )

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    return Response(
        content=buffer.getvalue(),
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="apptracker-backup-{stamp}.zip"'
        },
    )


@router.post("/restore", response_model=MessageOut)
async def restore_backup(file: UploadFile = File(...)) -> MessageOut:
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Backup file is empty")
    if len(raw) > _MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=400, detail="Backup file is too large")

    try:
        archive = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise HTTPException(
            status_code=400, detail="Not a valid AppTracker backup (.zip expected)"
        ) from None

    return _restore_zip(archive)


def _restore_zip(archive: zipfile.ZipFile) -> MessageOut:
    names = set(archive.namelist())
    if DB_NAME not in names:
        raise HTTPException(
            status_code=400, detail=f"Backup is missing {DB_NAME}"
        )

    # Swapping the database under a running sync would corrupt or lose data.
    if not sync_lock.try_acquire():
        raise HTTPException(
            status_code=409,
            detail="An inbox sync is running. Try again once it finishes.",
        )
    try:
        # Instant-sync watchers hold connections opened from the old data.
        with idle.suspended():
            _restore_archive(archive, names)
    finally:
        sync_lock.release()

    return MessageOut(
        message="Backup restored. Restart AppTracker to finish loading it."
    )


def _restore_archive(archive: zipfile.ZipFile, names: set[str]) -> None:
    data_dir = settings.data_path
    with tempfile.TemporaryDirectory() as tmp:
        staged_db = Path(tmp) / DB_NAME
        staged_db.write_bytes(archive.read(DB_NAME))

        # Reject a corrupt, unrelated or too-new database before touching live data.
        try:
            auto_backup.check_restorable_db(staged_db)
        except auto_backup.BackupError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None

        staged_key = None
        if KEY_NAME in names:
            staged_key = Path(tmp) / KEY_NAME
            staged_key.write_bytes(archive.read(KEY_NAME))

        # Keep the current dataset recoverable if the swap goes wrong.
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        rollback = data_dir / f"pre-restore-{stamp}"
        rollback.mkdir(parents=True, exist_ok=True)
        engine.dispose()
        for name in _LIVE_FILES:
            existing = data_dir / name
            if existing.exists():
                shutil.move(str(existing), str(rollback / name))

        try:
            shutil.copy2(staged_db, data_dir / DB_NAME)
            if staged_key is not None:
                shutil.copy2(staged_key, data_dir / KEY_NAME)
            elif (rollback / KEY_NAME).exists():
                # No key in the archive: the existing one is the best chance of
                # still decrypting saved credentials.
                shutil.copy2(rollback / KEY_NAME, data_dir / KEY_NAME)
        except OSError as exc:
            # Put the previous dataset back exactly as it was.
            for name in _LIVE_FILES:
                (data_dir / name).unlink(missing_ok=True)
                if (rollback / name).exists():
                    shutil.move(str(rollback / name), str(data_dir / name))
            raise HTTPException(
                status_code=500,
                detail=f"Restore failed; your previous data was kept: {exc}",
            ) from exc

    # Secrets in the restored database are encrypted with the restored key.
    reset_cipher()
    init_db()


# ---------- Scheduled backups ----------
class AutoBackupItem(BaseModel):
    name: str
    size_bytes: int
    created_at: str


class AutoBackupStatus(BaseModel):
    enabled: bool
    folder: str
    interval_hours: int
    keep: int
    last_backup_at: str | None = None
    last_error: str | None = None
    backups: list[AutoBackupItem] = Field(default_factory=list)


class AutoBackupUpdate(BaseModel):
    enabled: bool | None = None
    folder: str | None = Field(default=None, max_length=1024)
    interval_hours: int | None = None
    keep: int | None = None


class AutoBackupRestoreIn(BaseModel):
    name: str = Field(max_length=255)


def _bad_request(exc: auto_backup.BackupError) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/auto", response_model=AutoBackupStatus)
def auto_backup_status(db: Session = Depends(get_db)) -> dict:
    return auto_backup.status(db)


@router.put("/auto", response_model=AutoBackupStatus)
def update_auto_backup(
    payload: AutoBackupUpdate, db: Session = Depends(get_db)
) -> dict:
    try:
        config = auto_backup.save_config(db, **payload.model_dump())
    except auto_backup.BackupError as exc:
        raise _bad_request(exc) from None
    schedule_auto_backup(config.enabled, config.interval_hours)
    return auto_backup.status(db)


@router.post("/auto/run", response_model=AutoBackupStatus)
def run_auto_backup(db: Session = Depends(get_db)) -> dict:
    try:
        auto_backup.run_backup(db)
    except auto_backup.BackupError as exc:
        raise _bad_request(exc) from None
    return auto_backup.status(db)


@router.post("/auto/restore", response_model=MessageOut)
def restore_auto_backup(
    payload: AutoBackupRestoreIn, db: Session = Depends(get_db)
) -> MessageOut:
    """Restore a listed backup. The current data is moved to pre-restore-*."""
    folder = auto_backup.get_config(db).folder
    # Release this request's connection: the swap can't move a database file
    # that is still open (Windows refuses).
    db.close()
    try:
        path = auto_backup.resolve_backup(folder, payload.name)
        archive = zipfile.ZipFile(path)
    except auto_backup.BackupError as exc:
        raise _bad_request(exc) from None
    except (zipfile.BadZipFile, OSError):
        raise HTTPException(
            status_code=400, detail="That backup file is damaged or unreadable."
        ) from None
    with archive:
        return _restore_zip(archive)
