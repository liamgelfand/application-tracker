"""OAuth sign-in, token refresh and XOAUTH2 with the network mocked out."""
from __future__ import annotations

import base64
import hashlib
import threading
import time
import urllib.parse
from datetime import timedelta

import pytest

from app.core.security import decrypt, encrypt
from app.db import SessionLocal
from app.models import EmailAccount
from app.services.email import idle, imap_client, oauth, poller

SECRET_VALUES = ("client-secret-xyz", "refresh-abc", "access-123", "app-pw")


@pytest.fixture(autouse=True)
def no_watchers(monkeypatch):
    """Account changes call idle.refresh(); never open real IMAP connections."""
    monkeypatch.setattr(idle, "refresh", lambda restart=None: None)


@pytest.fixture()
def token_endpoint(monkeypatch):
    """Record token requests and answer with the queued responses."""
    calls: list[tuple[str, dict]] = []
    responses: list[object] = []

    def fake_post(url, data):
        calls.append((url, dict(data)))
        reply = responses.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(oauth, "_post_form", fake_post)
    return calls, responses


@pytest.fixture()
def db(client):
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _oauth_account(db, *, auth_type=oauth.GOOGLE, secret="client-secret-xyz", **extra):
    account = EmailAccount(
        name="Gmail",
        imap_host="imap.gmail.com",
        username="me@gmail.com",
        auth_type=auth_type,
        oauth_client_id="client-id.apps.googleusercontent.com",
        oauth_client_secret_encrypted=encrypt(secret),
        **extra,
    )
    db.add(account)
    db.commit()
    return account


def _signed_in(db, *, expires_in_s: int, **extra):
    return _oauth_account(
        db,
        oauth_refresh_token_encrypted=encrypt("refresh-abc"),
        oauth_access_token_encrypted=encrypt("access-123"),
        oauth_expires_at=oauth._utcnow() + timedelta(seconds=expires_in_s),
        **extra,
    )


# ---------- PKCE + state ----------
def test_pkce_challenge_is_s256_of_verifier():
    verifier, challenge = oauth.make_pkce_pair()
    assert 43 <= len(verifier) <= 128
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    assert challenge == expected.rstrip(b"=").decode()
    assert oauth.make_pkce_pair()[0] != verifier


def test_authorization_url_carries_pkce_state_and_scope(db):
    account = _oauth_account(db)
    url = oauth.build_authorization_url(account)

    parsed = urllib.parse.urlparse(url)
    params = dict(urllib.parse.parse_qsl(parsed.query))
    assert parsed.netloc == "accounts.google.com"
    assert params["client_id"] == account.oauth_client_id
    assert params["scope"] == "https://mail.google.com/"
    assert params["code_challenge_method"] == "S256"
    assert params["redirect_uri"].startswith("http://127.0.0.1:")
    assert params["redirect_uri"].endswith(oauth.CALLBACK_PATH)
    assert params["access_type"] == "offline"
    assert "client_secret" not in params

    pending = oauth.consume_state(params["state"])
    assert pending.account_id == account.id
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(pending.code_verifier.encode()).digest()
    ).rstrip(b"=").decode()
    assert params["code_challenge"] == challenge


def test_microsoft_scope_requests_imap_and_offline_access(db):
    account = _oauth_account(db, auth_type=oauth.MICROSOFT, secret=None)
    params = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(
        oauth.build_authorization_url(account)).query))
    assert params["scope"] == "https://outlook.office.com/IMAP.AccessAsUser.All offline_access"


def test_state_is_single_use():
    oauth._pending["s1"] = oauth.PendingAuth(1, "v", "uri", time.monotonic())
    assert oauth.consume_state("s1").account_id == 1
    with pytest.raises(oauth.OAuthError):
        oauth.consume_state("s1")


def test_unknown_missing_and_expired_state_are_rejected():
    with pytest.raises(oauth.OAuthError):
        oauth.consume_state(None)
    with pytest.raises(oauth.OAuthError):
        oauth.consume_state("forged")
    oauth._pending["old"] = oauth.PendingAuth(
        1, "v", "uri", time.monotonic() - oauth.STATE_TTL_SECONDS - 1
    )
    with pytest.raises(oauth.OAuthError, match="expired"):
        oauth.consume_state("old")


def test_password_account_cannot_start_oauth(db):
    account = EmailAccount(name="x", imap_host="h", username="u", password_encrypted=encrypt("p"))
    db.add(account)
    db.commit()
    with pytest.raises(oauth.OAuthError):
        oauth.build_authorization_url(account)


# ---------- Callback endpoint ----------
def _start(client, account_id) -> dict:
    r = client.post(f"/api/email-accounts/{account_id}/oauth/start")
    assert r.status_code == 200
    return dict(urllib.parse.parse_qsl(urllib.parse.urlparse(r.json()["auth_url"]).query))


def test_callback_exchanges_code_with_verifier_and_stores_encrypted_tokens(
    client, db, token_endpoint
):
    calls, responses = token_endpoint
    account = _oauth_account(db)
    params = _start(client, account.id)
    pending_verifier = oauth._pending[params["state"]].code_verifier
    responses.append(
        {"access_token": "access-123", "refresh_token": "refresh-abc", "expires_in": 3599}
    )

    r = client.get(
        "/api/email-accounts/oauth/callback",
        params={"state": params["state"], "code": "auth-code"},
    )
    assert r.status_code == 200
    assert "Signed in" in r.text

    (url, data), = calls
    assert url == oauth.PROVIDERS[oauth.GOOGLE].token_url
    assert data["grant_type"] == "authorization_code"
    assert data["code"] == "auth-code"
    assert data["code_verifier"] == pending_verifier
    assert data["redirect_uri"] == params["redirect_uri"]
    assert data["client_secret"] == "client-secret-xyz"

    db.expire_all()
    stored = db.get(EmailAccount, account.id)
    assert stored.oauth_refresh_token_encrypted != "refresh-abc"
    assert decrypt(stored.oauth_refresh_token_encrypted) == "refresh-abc"
    assert decrypt(stored.oauth_access_token_encrypted) == "access-123"
    assert stored.oauth_expires_at > oauth._utcnow() + timedelta(minutes=59)

    # The same state can't be replayed.
    r = client.get(
        "/api/email-accounts/oauth/callback",
        params={"state": params["state"], "code": "auth-code"},
    )
    assert r.status_code == 400
    assert len(calls) == 1


def test_callback_with_forged_state_stores_nothing(client, db, token_endpoint):
    calls, _ = token_endpoint
    account = _oauth_account(db)
    _start(client, account.id)

    r = client.get(
        "/api/email-accounts/oauth/callback", params={"state": "forged", "code": "evil"}
    )
    assert r.status_code == 400
    assert calls == []
    db.expire_all()
    assert db.get(EmailAccount, account.id).oauth_refresh_token_encrypted is None


def test_callback_reports_consent_errors_escaped(client, db, token_endpoint):
    calls, _ = token_endpoint
    account = _oauth_account(db)
    params = _start(client, account.id)
    r = client.get(
        "/api/email-accounts/oauth/callback",
        params={
            "state": params["state"],
            "error": "access_denied",
            "error_description": "<script>x</script>",
        },
    )
    assert r.status_code == 400
    assert "<script>" not in r.text
    assert calls == []


def test_microsoft_public_client_sends_no_secret(client, db, token_endpoint):
    calls, responses = token_endpoint
    account = _oauth_account(db, auth_type=oauth.MICROSOFT, secret=None)
    params = _start(client, account.id)
    responses.append({"access_token": "a", "refresh_token": "r", "expires_in": 3600})
    client.get(
        "/api/email-accounts/oauth/callback",
        params={"state": params["state"], "code": "c"},
    )
    (url, data), = calls
    assert "login.microsoftonline.com" in url
    assert "client_secret" not in data


# ---------- Token refresh ----------
def test_fresh_token_is_used_without_refreshing(db, token_endpoint):
    calls, _ = token_endpoint
    account = _signed_in(db, expires_in_s=600)
    assert oauth.get_access_token(db, account) == "access-123"
    assert calls == []


def test_token_within_60s_of_expiry_is_refreshed(db, token_endpoint):
    calls, responses = token_endpoint
    account = _signed_in(db, expires_in_s=30)
    # No refresh_token in the reply: the stored one must be kept.
    responses.append({"access_token": "access-new", "expires_in": 3600})

    assert oauth.get_access_token(db, account) == "access-new"
    (_, data), = calls
    assert data == {
        "grant_type": "refresh_token",
        "refresh_token": "refresh-abc",
        "client_id": account.oauth_client_id,
        "client_secret": "client-secret-xyz",
    }
    db.expire_all()
    stored = db.get(EmailAccount, account.id)
    assert decrypt(stored.oauth_access_token_encrypted) == "access-new"
    assert decrypt(stored.oauth_refresh_token_encrypted) == "refresh-abc"


def test_rotated_refresh_token_is_stored(db, token_endpoint):
    _, responses = token_endpoint
    account = _signed_in(db, expires_in_s=-5)
    responses.append({"access_token": "a2", "refresh_token": "refresh-2", "expires_in": 3600})
    oauth.get_access_token(db, account)
    assert decrypt(account.oauth_refresh_token_encrypted) == "refresh-2"


def test_concurrent_refreshes_hit_the_token_endpoint_once(client, token_endpoint, monkeypatch):
    calls, _ = token_endpoint
    setup = SessionLocal()
    account_id = _signed_in(setup, expires_in_s=0).id
    setup.close()

    def slow_post(url, data):
        calls.append((url, data))
        time.sleep(0.2)
        return {"access_token": "shared", "expires_in": 3600}

    monkeypatch.setattr(oauth, "_post_form", slow_post)
    results: list[str] = []

    def worker():
        session = SessionLocal()
        try:
            results.append(oauth.get_access_token(session, session.get(EmailAccount, account_id)))
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(calls) == 1
    assert results == ["shared"] * 3


def test_failed_refresh_raises_oauth_error(db, token_endpoint):
    _, responses = token_endpoint
    account = _signed_in(db, expires_in_s=0)
    responses.append(oauth.OAuthError("Token request failed: invalid_grant"))
    with pytest.raises(oauth.OAuthError, match="invalid_grant"):
        oauth.get_access_token(db, account)


def test_not_signed_in_raises(db):
    account = _oauth_account(db)
    with pytest.raises(oauth.OAuthError, match="Not signed in"):
        oauth.get_access_token(db, account)


# ---------- XOAUTH2 ----------
def test_xoauth2_string_format():
    assert oauth.xoauth2_string("me@gmail.com", "tok") == (
        b"user=me@gmail.com\x01auth=Bearer tok\x01\x01"
    )


class _AuthIMAP:
    def __init__(self):
        self.mechanism = None
        self.responses: list[bytes] = []
        self.logged_in = False

    def authenticate(self, mechanism, authobject):
        self.mechanism = mechanism
        self.responses.append(authobject(b""))
        # A failing server sends a second (error) challenge.
        self.responses.append(authobject(b'{"status":"400"}'))
        return "OK", [b"Success"]

    def login(self, *_):
        self.logged_in = True


def test_connect_uses_xoauth2_with_token(monkeypatch):
    conn = _AuthIMAP()
    monkeypatch.setattr(imap_client.imaplib, "IMAP4_SSL", lambda *a, **kw: conn)
    imap_client._connect("imap.gmail.com", 993, "me@gmail.com", "", True, oauth_token="tok")
    assert conn.mechanism == "XOAUTH2"
    assert conn.responses == [oauth.xoauth2_string("me@gmail.com", "tok"), b""]
    assert not conn.logged_in


def test_connect_uses_login_without_token(monkeypatch):
    conn = _AuthIMAP()
    monkeypatch.setattr(imap_client.imaplib, "IMAP4_SSL", lambda *a, **kw: conn)
    imap_client._connect("imap.example.com", 993, "u", "pw", True)
    assert conn.logged_in
    assert conn.mechanism is None


# ---------- Secrets never leave the server ----------
def _assert_no_secrets(text: str) -> None:
    for value in SECRET_VALUES:
        assert value not in text
    assert "encrypted" not in text


def test_account_api_never_returns_secrets(client, db):
    r = client.post(
        "/api/email-accounts",
        json={
            "name": "Gmail",
            "imap_host": "imap.gmail.com",
            "username": "me@gmail.com",
            "auth_type": "oauth_google",
            "oauth_client_id": " cid ",
            "oauth_client_secret": "client-secret-xyz",
            "instant_sync": True,
        },
    )
    assert r.status_code == 201
    _assert_no_secrets(r.text)
    body = r.json()
    assert body["auth_type"] == "oauth_google"
    assert body["has_oauth_client_secret"] is True
    assert body["has_oauth_token"] is False
    assert body["instant_sync"] is True
    assert "oauth_client_id" not in body

    account = db.get(EmailAccount, body["id"])
    assert account.oauth_client_id == "cid"
    assert decrypt(account.oauth_client_secret_encrypted) == "client-secret-xyz"
    account.oauth_refresh_token_encrypted = encrypt("refresh-abc")
    account.oauth_access_token_encrypted = encrypt("access-123")
    db.commit()

    listing = client.get("/api/email-accounts")
    _assert_no_secrets(listing.text)
    assert listing.json()[0]["has_oauth_token"] is True

    password_account = client.post(
        "/api/email-accounts",
        json={"name": "p", "imap_host": "h", "username": "u", "password": "app-pw"},
    )
    _assert_no_secrets(password_account.text)
    assert password_account.json()["has_password"] is True


def test_create_validates_credentials_for_auth_type(client):
    base = {"name": "x", "imap_host": "h", "username": "u"}
    assert client.post("/api/email-accounts", json=base).status_code == 422
    assert client.post(
        "/api/email-accounts", json={**base, "auth_type": "oauth_microsoft"}
    ).status_code == 422
    assert client.post(
        "/api/email-accounts", json={**base, "auth_type": "smtp", "password": "p"}
    ).status_code == 422


def test_changing_client_id_signs_the_account_out(client, db):
    account = _signed_in(db, expires_in_s=600)
    r = client.patch(f"/api/email-accounts/{account.id}", json={"oauth_client_id": "other"})
    assert r.json()["has_oauth_token"] is False
    db.expire_all()
    stored = db.get(EmailAccount, account.id)
    assert stored.oauth_access_token_encrypted is None
    # Unrelated edits keep the sign-in.
    other = _signed_in(db, expires_in_s=600)
    r = client.patch(f"/api/email-accounts/{other.id}", json={"instant_sync": True})
    assert r.json()["has_oauth_token"] is True


def test_sync_now_requires_oauth_sign_in(client, db):
    account = _oauth_account(db)
    r = client.post(f"/api/email-accounts/{account.id}/sync")
    assert r.status_code == 409
    assert "not signed in" in r.json()["detail"]


# ---------- Poller ----------
def test_poller_passes_fresh_access_token_to_imap(db, token_endpoint, monkeypatch):
    _, responses = token_endpoint
    account = _signed_in(db, expires_in_s=10)
    responses.append({"access_token": "access-new", "expires_in": 3600})
    seen: dict = {}

    def fake_fetch(**kw):
        seen.update(kw)
        return [], None, None

    monkeypatch.setattr(poller, "get_active_provider", lambda _db: object())
    monkeypatch.setattr(poller.imap_client, "fetch_new_emails", fake_fetch)

    poller.sync_account(db, account)
    assert seen["oauth_token"] == "access-new"
    assert seen["password"] == ""


def test_poller_skips_oauth_account_that_is_not_signed_in(db, monkeypatch):
    account = _oauth_account(db)
    monkeypatch.setattr(
        poller.imap_client, "fetch_new_emails",
        lambda **kw: pytest.fail("must not connect"),
    )
    stats = poller.sync_account(db, account)
    assert stats["skipped"] == "oauth"
