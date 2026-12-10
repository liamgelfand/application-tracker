"""OAuth2 sign-in for Gmail and Microsoft 365 / Outlook.com inboxes.

Installed-app flow: the consent page redirects the browser back to this
server's loopback callback, and PKCE protects the code exchange. Each user
registers their own OAuth client (see docs/oauth.md); nothing is embedded
here. `state` is single-use, short-lived and bound to one account, which is
what stops a forged callback (CSRF) from attaching someone else's mailbox.
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from ...core.security import decrypt, encrypt
from ...models import EmailAccount
from ...ports import server_port

logger = logging.getLogger("tracker.oauth")

PASSWORD = "password"
GOOGLE = "oauth_google"
MICROSOFT = "oauth_microsoft"
AUTH_TYPES = (PASSWORD, GOOGLE, MICROSOFT)

CALLBACK_PATH = "/api/email-accounts/oauth/callback"

# Refresh an access token this close to its expiry.
REFRESH_MARGIN = timedelta(seconds=60)
# How long a started sign-in may take before its state is rejected.
STATE_TTL_SECONDS = 600
_HTTP_TIMEOUT = 30


@dataclass(frozen=True)
class Provider:
    label: str
    auth_url: str
    token_url: str
    scope: str
    extra_params: dict[str, str] = field(default_factory=dict)


PROVIDERS: dict[str, Provider] = {
    # IMAP only accepts the full-mail scope; gmail.readonly is API-only.
    GOOGLE: Provider(
        label="Google",
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scope="https://mail.google.com/",
        # offline + consent so Google always returns a refresh token.
        extra_params={"access_type": "offline", "prompt": "consent"},
    ),
    MICROSOFT: Provider(
        label="Microsoft",
        auth_url="https://login.microsoftonline.com/common/oauth2/v2.0/authorize",
        token_url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
        scope="https://outlook.office.com/IMAP.AccessAsUser.All offline_access",
        extra_params={"prompt": "select_account"},
    ),
}


class OAuthError(Exception):
    """Sign-in or token refresh failed; the message is safe to show the user."""


def is_oauth(account: EmailAccount) -> bool:
    return account.auth_type in PROVIDERS


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


# ---------- PKCE + state ----------
def make_pkce_pair() -> tuple[str, str]:
    """(code_verifier, S256 code_challenge) per RFC 7636."""
    verifier = secrets.token_urlsafe(64)  # 86 chars, within the 43-128 limit
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


@dataclass
class PendingAuth:
    account_id: int
    code_verifier: str
    redirect_uri: str
    created: float


_pending: dict[str, PendingAuth] = {}
_pending_lock = threading.Lock()


def redirect_uri() -> str:
    # Loopback IP literal: both Google and Microsoft accept any port on it.
    return f"http://127.0.0.1:{server_port()}{CALLBACK_PATH}"


def build_authorization_url(account: EmailAccount) -> str:
    """Consent-page URL for `account`, remembering its state and PKCE verifier."""
    provider = PROVIDERS.get(account.auth_type)
    if provider is None:
        raise OAuthError("This inbox uses a password, not OAuth sign-in.")
    if not account.oauth_client_id:
        raise OAuthError("Enter your OAuth client ID first.")

    verifier, challenge = make_pkce_pair()
    state = secrets.token_urlsafe(32)
    uri = redirect_uri()
    now = time.monotonic()
    with _pending_lock:
        for key in [k for k, p in _pending.items() if now - p.created > STATE_TTL_SECONDS]:
            del _pending[key]
        _pending[state] = PendingAuth(account.id, verifier, uri, now)

    params = {
        "client_id": account.oauth_client_id,
        "response_type": "code",
        "redirect_uri": uri,
        "scope": provider.scope,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "login_hint": account.username,
        **provider.extra_params,
    }
    return f"{provider.auth_url}?{urllib.parse.urlencode(params)}"


def consume_state(state: str | None) -> PendingAuth:
    """Validate and retire a callback's state. Each state works exactly once."""
    if not state:
        raise OAuthError("Missing state parameter.")
    with _pending_lock:
        pending = _pending.pop(state, None)
    if pending is None:
        raise OAuthError("Unknown or already used sign-in request. Start again from Settings.")
    if time.monotonic() - pending.created > STATE_TTL_SECONDS:
        raise OAuthError("Sign-in request expired. Start again from Settings.")
    return pending


# ---------- Token endpoint ----------
def _post_form(url: str, data: dict[str, str]) -> dict:
    body = urllib.parse.urlencode(data).encode()
    request = urllib.request.Request(
        url, data=body, method="POST", headers={"Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=_HTTP_TIMEOUT) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode())
        except (ValueError, OSError):
            detail = {}
        message = detail.get("error_description") or detail.get("error") or str(exc)
        raise OAuthError(f"Token request failed: {message}") from None
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise OAuthError(f"Token request failed: {exc}") from None


def _token_request(account: EmailAccount, data: dict[str, str]) -> dict:
    provider = PROVIDERS[account.auth_type]
    data = {**data, "client_id": account.oauth_client_id or ""}
    # Google desktop clients need their secret; Microsoft public clients must
    # not send one. Only send what the user configured.
    client_secret = decrypt(account.oauth_client_secret_encrypted)
    if client_secret:
        data["client_secret"] = client_secret
    tokens = _post_form(provider.token_url, data)
    if not tokens.get("access_token"):
        raise OAuthError("Token response did not include an access token.")
    return tokens


def _store_tokens(account: EmailAccount, tokens: dict) -> None:
    account.oauth_access_token_encrypted = encrypt(tokens["access_token"])
    # Refresh responses may omit the refresh token: keep the one we have.
    if tokens.get("refresh_token"):
        account.oauth_refresh_token_encrypted = encrypt(tokens["refresh_token"])
    try:
        lifetime = int(tokens.get("expires_in") or 3600)
    except (TypeError, ValueError):
        lifetime = 3600
    account.oauth_expires_at = _utcnow() + timedelta(seconds=lifetime)


def complete_authorization(db: Session, pending: PendingAuth, code: str) -> EmailAccount:
    """Exchange the authorization code and store the tokens on the account."""
    account = db.get(EmailAccount, pending.account_id)
    if account is None or not is_oauth(account):
        raise OAuthError("The inbox for this sign-in no longer exists.")
    tokens = _token_request(
        account,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": pending.redirect_uri,
            "code_verifier": pending.code_verifier,
        },
    )
    if not tokens.get("refresh_token") and not account.oauth_refresh_token_encrypted:
        raise OAuthError(
            "No refresh token was returned. Remove AppTracker's access from your "
            "account permissions and sign in again."
        )
    _store_tokens(account, tokens)
    db.commit()
    return account


def clear_tokens(account: EmailAccount) -> None:
    account.oauth_refresh_token_encrypted = None
    account.oauth_access_token_encrypted = None
    account.oauth_expires_at = None


# ---------- Access tokens ----------
_refresh_locks: dict[int, threading.Lock] = {}
_refresh_locks_guard = threading.Lock()


def _refresh_lock(account_id: int) -> threading.Lock:
    with _refresh_locks_guard:
        return _refresh_locks.setdefault(account_id, threading.Lock())


def get_access_token(db: Session, account: EmailAccount) -> str:
    """A valid access token, refreshed first when it expires within 60s.

    Serialized per account so the IDLE watcher and a sync never redeem the
    same refresh token at once (Microsoft rotates them).
    """
    with _refresh_lock(account.id):
        # Another thread may have refreshed while we waited.
        db.refresh(account)
        token = decrypt(account.oauth_access_token_encrypted)
        expires = account.oauth_expires_at
        if token and expires is not None and expires - _utcnow() > REFRESH_MARGIN:
            return token

        refresh_token = decrypt(account.oauth_refresh_token_encrypted)
        if not refresh_token:
            raise OAuthError("Not signed in. Use Sign in in Settings.")
        logger.info("Refreshing OAuth access token for account %s", account.id)
        tokens = _token_request(
            account, {"grant_type": "refresh_token", "refresh_token": refresh_token}
        )
        _store_tokens(account, tokens)
        db.commit()
        return tokens["access_token"]


def imap_credentials(db: Session, account: EmailAccount) -> tuple[str, str | None]:
    """(password, oauth_access_token) for an IMAP connection.

    Password accounts return (password, None); OAuth accounts ("", token).
    Raises OAuthError when the account can't authenticate yet.
    """
    if is_oauth(account):
        return "", get_access_token(db, account)
    password = decrypt(account.password_encrypted)
    if not password:
        raise OAuthError("Account has no stored password")
    return password, None


def xoauth2_string(username: str, access_token: str) -> bytes:
    """SASL XOAUTH2 initial response (imaplib base64-encodes it)."""
    return f"user={username}\x01auth=Bearer {access_token}\x01\x01".encode()
