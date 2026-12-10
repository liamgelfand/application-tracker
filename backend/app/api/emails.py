from __future__ import annotations

import html
import logging
import threading
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import Integer, cast, select
from sqlalchemy.orm import Session

from ..core.security import decrypt, encrypt
from ..db import SessionLocal, get_db
from ..models import EmailAccount, ProcessedEmail
from ..schemas import (
    ConnectionTestRequest,
    ConnectionTestResult,
    EmailAccountCreate,
    EmailAccountOut,
    EmailAccountUpdate,
    MessageOut,
    OAuthStartOut,
    SyncProgressOut,
    SyncStartedOut,
)
from ..services import sync_lock, sync_progress
from ..services.email import idle, imap_client, oauth
from ..services.email.poller import sync_account, sync_active_accounts

logger = logging.getLogger("tracker.email_api")

router = APIRouter(prefix="/api/email-accounts", tags=["email"])


@router.get("/sync-progress", response_model=SyncProgressOut)
def get_sync_progress() -> SyncProgressOut:
    return SyncProgressOut(**sync_progress.get())


def _account_out(account: EmailAccount) -> EmailAccountOut:
    """Secrets and tokens stay server-side; the UI only learns what is stored."""
    return EmailAccountOut(
        id=account.id,
        name=account.name,
        imap_host=account.imap_host,
        imap_port=account.imap_port,
        username=account.username,
        use_ssl=account.use_ssl,
        folder=account.folder,
        active=account.active,
        auth_type=account.auth_type,
        instant_sync=account.instant_sync,
        has_password=bool(account.password_encrypted),
        has_oauth_client_secret=bool(account.oauth_client_secret_encrypted),
        has_oauth_token=bool(account.oauth_refresh_token_encrypted),
        last_synced_at=account.last_synced_at,
        created_at=account.created_at,
    )


@router.get("", response_model=list[EmailAccountOut])
def list_accounts(db: Session = Depends(get_db)) -> list[EmailAccountOut]:
    return [_account_out(a) for a in db.execute(select(EmailAccount)).scalars().all()]


@router.post("", response_model=EmailAccountOut, status_code=201)
def create_account(
    payload: EmailAccountCreate, db: Session = Depends(get_db)
) -> EmailAccountOut:
    data = payload.model_dump()
    password = data.pop("password")
    client_secret = data.pop("oauth_client_secret")
    if data["oauth_client_id"]:
        data["oauth_client_id"] = data["oauth_client_id"].strip()
    account = EmailAccount(
        **data,
        password_encrypted=encrypt(password),
        oauth_client_secret_encrypted=encrypt(client_secret),
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    idle.refresh()
    return _account_out(account)


@router.patch("/{account_id}", response_model=EmailAccountOut)
def update_account(
    account_id: int, payload: EmailAccountUpdate, db: Session = Depends(get_db)
) -> EmailAccountOut:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    data = payload.model_dump(exclude_unset=True)
    if "password" in data:
        password = data.pop("password")
        if password:
            account.password_encrypted = encrypt(password)
    if "oauth_client_secret" in data:
        client_secret = data.pop("oauth_client_secret")
        if client_secret:
            account.oauth_client_secret_encrypted = encrypt(client_secret)
    if data.get("oauth_client_id"):
        data["oauth_client_id"] = data["oauth_client_id"].strip()
    # Tokens belong to one provider and client; switching needs a new sign-in.
    if any(
        key in data and data[key] != getattr(account, key)
        for key in ("auth_type", "oauth_client_id")
    ):
        oauth.clear_tokens(account)
    for key, value in data.items():
        setattr(account, key, value)
    db.commit()
    db.refresh(account)
    idle.refresh(restart=account.id)
    return _account_out(account)


@router.delete("/{account_id}", response_model=MessageOut)
def delete_account(account_id: int, db: Session = Depends(get_db)) -> MessageOut:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    db.delete(account)
    db.commit()
    idle.refresh()
    return MessageOut(message="Account deleted")


@router.post("/{account_id}/oauth/start", response_model=OAuthStartOut)
def start_oauth(account_id: int, db: Session = Depends(get_db)) -> OAuthStartOut:
    """Consent-page URL for the UI to open; the provider then redirects the
    browser to /oauth/callback below."""
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        return OAuthStartOut(auth_url=oauth.build_authorization_url(account))
    except oauth.OAuthError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


def _callback_page(title: str, message: str, status_code: int = 200) -> HTMLResponse:
    body = (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(title)}</title></head>"
        "<body style='font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto'>"
        f"<h2>{html.escape(title)}</h2><p>{html.escape(message)}</p></body></html>"
    )
    return HTMLResponse(body, status_code=status_code, headers={"Cache-Control": "no-store"})


@router.get("/oauth/callback", include_in_schema=False)
def oauth_callback(
    state: str | None = None,
    code: str | None = None,
    error: str | None = None,
    error_description: str | None = None,
    db: Session = Depends(get_db),
) -> HTMLResponse:
    """Where the consent page sends the browser back. It's a top-level GET
    from the provider's site, so there is no same-origin request to check:
    CSRF protection is the single-use `state` minted by /oauth/start, and
    nothing is exchanged or stored without it."""
    try:
        pending = oauth.consume_state(state)
    except oauth.OAuthError as exc:
        return _callback_page("Sign-in failed", str(exc), 400)
    if error:
        return _callback_page("Sign-in cancelled", error_description or error, 400)
    if not code:
        return _callback_page("Sign-in failed", "No authorization code was returned.", 400)
    try:
        account = oauth.complete_authorization(db, pending, code)
    except oauth.OAuthError as exc:
        logger.warning("OAuth sign-in for account %s failed: %s", pending.account_id, exc)
        return _callback_page("Sign-in failed", str(exc), 400)
    idle.refresh(restart=account.id)
    return _callback_page(
        "Signed in",
        f"AppTracker can now read {account.username}. You can close this tab.",
    )


@router.post("/test", response_model=ConnectionTestResult)
def test_connection(payload: ConnectionTestRequest) -> ConnectionTestResult:
    ok, message = imap_client.test_connection(
        host=payload.imap_host,
        port=payload.imap_port,
        username=payload.username,
        password=payload.password,
        use_ssl=payload.use_ssl,
        folder=payload.folder,
    )
    return ConnectionTestResult(ok=ok, message=message)


@router.post("/{account_id}/test", response_model=ConnectionTestResult)
def test_saved_account(account_id: int, db: Session = Depends(get_db)) -> ConnectionTestResult:
    """Test a saved account with its stored password or OAuth sign-in."""
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    try:
        password, token = oauth.imap_credentials(db, account)
    except oauth.OAuthError as exc:
        return ConnectionTestResult(ok=False, message=str(exc))
    ok, message = imap_client.test_connection(
        host=account.imap_host,
        port=account.imap_port,
        username=account.username,
        password=password,
        use_ssl=account.use_ssl,
        folder=account.folder,
        oauth_token=token,
    )
    return ConnectionTestResult(ok=ok, message=message)


@router.post("/{account_id}/reset", response_model=MessageOut)
def reset_processed(
    account_id: int,
    sync: bool = Query(False),
    db: Session = Depends(get_db),
) -> MessageOut:
    """Roll back the last 10 processed emails so the next sync re-analyzes only recent mail.

    This DELETES processed markers — Claude/Ollama will be called again on those 10.
    Prefer /catch-up to recover missed mail without re-spending credits.

    Holds the sync lock (409 if a sync is running) so a sync in flight can't
    overwrite the rolled-back cursor. With `sync=true` the re-analysis starts
    in the background under that same lock.
    """
    if sync:
        account = _syncable_account(db, account_id)
    else:
        account = db.get(EmailAccount, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

    _acquire_sync_lock()
    try:
        message = _reset_recent(db, account)
    except Exception:
        sync_lock.release()
        raise
    if not sync:
        sync_lock.release()
        return MessageOut(message=message)
    _start_background(_sync_one, account_id, 25)
    return MessageOut(message=f"{message} Sync started.")


def _reset_recent(db: Session, account: EmailAccount) -> str:
    # Find the 10 most recently processed emails ordered by UID descending.
    # UIDs are stored as text, so compare numerically ("99" < "100"), and
    # leave out markers retired by a UIDVALIDITY change ("<validity>:<uid>").
    recent = (
        db.query(ProcessedEmail)
        .filter(
            ProcessedEmail.account_id == account.id,
            ~ProcessedEmail.message_uid.contains(":"),
        )
        .order_by(cast(ProcessedEmail.message_uid, Integer).desc(), ProcessedEmail.id.desc())
        .limit(10)
        .all()
    )

    if not recent:
        return "No processed emails to reset."

    ids = [r.id for r in recent]
    uids = [int(r.message_uid) for r in recent if r.message_uid and r.message_uid.isdigit()]

    db.query(ProcessedEmail).filter(ProcessedEmail.id.in_(ids)).delete(
        synchronize_session=False
    )

    # Roll last_seen_uid back to just before the oldest of the deleted emails.
    if uids:
        account.last_seen_uid = min(uids) - 1 if min(uids) > 0 else None

    db.commit()
    return f"Reset {len(ids)} recent email(s). Next sync will re-analyze them."


@router.post("/sync-all", response_model=SyncStartedOut)
def sync_all() -> SyncStartedOut:
    """Start syncing every active account in the background."""
    _acquire_sync_lock()
    _start_background(sync_active_accounts)
    return SyncStartedOut(started=True, message="Sync started.")


@router.post("/{account_id}/catch-up", response_model=SyncStartedOut)
def catch_up_missed(
    account_id: int,
    lookback: int = Query(75, ge=5, le=500),
    db: Session = Depends(get_db),
) -> SyncStartedOut:
    """Re-scan recent UIDs without re-billing already-classified mail.

    Lowers last_seen_uid by `lookback`, then syncs in the background. Messages
    already in processed_emails are skipped (no LLM). Only gaps from
    failed/skipped syncs are sent to the model.
    """
    account = _syncable_account(db, account_id)

    previous = account.last_seen_uid
    if previous is None or previous <= 0:
        return SyncStartedOut(
            started=False,
            message="Nothing to catch up — inbox has not been synced yet. Use Sync Now.",
        )

    _acquire_sync_lock()
    try:
        account.last_seen_uid = max(0, int(previous) - int(lookback))
        db.commit()
    except Exception:
        sync_lock.release()
        raise
    _start_background(_sync_one, account_id, lookback)
    return SyncStartedOut(
        started=True,
        message=(
            f"Catch-up started: re-scanning UIDs after {account.last_seen_uid} "
            f"(rolled back from {previous} by {lookback}). "
            "Already-processed mail will be skipped."
        ),
    )


@router.post("/{account_id}/sync", response_model=SyncStartedOut)
def sync_now(account_id: int, db: Session = Depends(get_db)) -> SyncStartedOut:
    _syncable_account(db, account_id)
    _acquire_sync_lock()
    _start_background(_sync_one, account_id, 25)
    return SyncStartedOut(started=True, message="Sync started.")


def _syncable_account(db: Session, account_id: int) -> EmailAccount:
    account = db.get(EmailAccount, account_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if oauth.is_oauth(account):
        if not account.oauth_refresh_token_encrypted:
            raise HTTPException(status_code=409, detail="Account is not signed in")
    elif not decrypt(account.password_encrypted):
        raise HTTPException(status_code=409, detail="Account has no stored password")
    return account


def _acquire_sync_lock() -> None:
    if not sync_lock.try_acquire():
        raise HTTPException(
            status_code=409, detail="A sync is already running. Try again when it finishes."
        )


def _sync_one(account_id: int, fetch_limit: int) -> None:
    db = SessionLocal()
    try:
        account = db.get(EmailAccount, account_id)
        if account is None:
            return
        stats = sync_account(db, account, fetch_limit=fetch_limit)
        logger.info("Synced account %s: %s", account.name, stats)
    finally:
        db.close()


def _start_background(target: Callable[..., None], *args: object) -> None:
    """Run a sync on a worker thread that owns (and finally releases) the
    sync lock the caller already acquired. Progress is reported through
    /sync-progress."""

    def run() -> None:
        try:
            target(*args)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Background sync failed: %s", exc)
            sync_progress.fail(f"Sync failed: {exc}")
        finally:
            sync_lock.release()

    try:
        threading.Thread(target=run, name="email-sync", daemon=True).start()
    except Exception:
        sync_lock.release()
        raise
