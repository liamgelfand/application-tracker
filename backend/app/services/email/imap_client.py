from __future__ import annotations

import email
import imaplib
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime

from bs4 import BeautifulSoup

from .oauth import xoauth2_string

logger = logging.getLogger("tracker.imap")

# Fetch at most this many bytes per message. Text parts come first in nearly
# all mail, so a capped fetch keeps the readable body while skipping the bulk
# of large attachments.
MAX_FETCH_BYTES = 1024 * 1024

_SIZE_RE = re.compile(rb"RFC822\.SIZE (\d+)")


@dataclass
class FetchedEmail:
    uid: int
    message_id: str | None
    subject: str
    sender: str
    received_at: datetime | None
    body: str


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:  # noqa: BLE001
        return value


def _extract_body(msg: email.message.Message) -> str:
    """Return a plain-text body, converting HTML when needed."""
    plain: str | None = None
    html: str | None = None

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype not in ("text/plain", "text/html"):
                continue  # never decode images, PDFs and other binary parts
            disp = str(part.get("Content-Disposition") or "")
            if "attachment" in disp or part.get_filename():
                continue
            try:
                payload = part.get_payload(decode=True)
            except Exception:  # noqa: BLE001
                continue
            if payload is None:
                continue
            charset = part.get_content_charset() or "utf-8"
            try:
                text = payload.decode(charset, errors="replace")
            except LookupError:
                text = payload.decode("utf-8", errors="replace")
            if ctype == "text/plain" and plain is None:
                plain = text
            elif ctype == "text/html" and html is None:
                html = text
    else:
        payload = msg.get_payload(decode=True)
        charset = msg.get_content_charset() or "utf-8"
        text = (payload or b"").decode(charset, errors="replace")
        if msg.get_content_type() == "text/html":
            html = text
        else:
            plain = text

    if plain:
        return plain.strip()
    if html:
        return BeautifulSoup(html, "html.parser").get_text(" ", strip=True)
    return ""


def _xoauth2_responder(username: str, access_token: str):
    """AUTHENTICATE callback: the token once, then an empty reply.

    On failure the server sends a JSON error as a second challenge and waits
    for an empty response before answering NO.
    """
    sent = False

    def respond(_challenge: bytes) -> bytes:
        nonlocal sent
        if sent:
            return b""
        sent = True
        return xoauth2_string(username, access_token)

    return respond


_CONNECT_TIMEOUT = 60
_CONNECT_ATTEMPTS = 3
_CONNECT_BACKOFF = 5.0


def _connect_once(
    host: str,
    port: int,
    username: str,
    password: str,
    use_ssl: bool,
    *,
    oauth_token: str | None = None,
) -> imaplib.IMAP4:
    # Timeout so a bad network/DNS can't hang the whole app on startup sync.
    if use_ssl:
        conn: imaplib.IMAP4 = imaplib.IMAP4_SSL(host, port, timeout=_CONNECT_TIMEOUT)
    else:
        conn = imaplib.IMAP4(host, port, timeout=_CONNECT_TIMEOUT)
    try:
        if oauth_token:
            conn.authenticate("XOAUTH2", _xoauth2_responder(username, oauth_token))
        else:
            conn.login(username, password)
    except Exception:
        try:
            conn.shutdown()
        except Exception:  # noqa: BLE001
            pass
        raise
    return conn


def _connect(
    host: str,
    port: int,
    username: str,
    password: str,
    use_ssl: bool,
    *,
    oauth_token: str | None = None,
) -> imaplib.IMAP4:
    """Open and authenticate: XOAUTH2 with an OAuth token, LOGIN otherwise.

    Retries transient network failures (timeouts, resets); a rejected login
    (``imaplib.IMAP4.error``) is not retried.
    """
    for attempt in range(1, _CONNECT_ATTEMPTS + 1):
        try:
            return _connect_once(
                host, port, username, password, use_ssl, oauth_token=oauth_token
            )
        except OSError as exc:  # TimeoutError, ssl.SSLError, ConnectionError, DNS
            if attempt == _CONNECT_ATTEMPTS:
                raise
            logger.warning(
                "IMAP connect to %s failed (%s); retry %d/%d",
                host, exc, attempt, _CONNECT_ATTEMPTS - 1,
            )
            time.sleep(_CONNECT_BACKOFF * attempt)
    raise RuntimeError("unreachable")  # pragma: no cover


def test_connection(
    host: str,
    port: int,
    username: str,
    password: str,
    use_ssl: bool,
    folder: str = "INBOX",
    *,
    oauth_token: str | None = None,
) -> tuple[bool, str]:
    try:
        conn = _connect(host, port, username, password, use_ssl, oauth_token=oauth_token)
    except Exception as exc:  # noqa: BLE001
        return False, f"Login failed: {exc}"
    try:
        status, _ = conn.select(folder, readonly=True)
        if status != "OK":
            return False, f"Could not open folder '{folder}'."
        return True, "Connection successful."
    except Exception as exc:  # noqa: BLE001
        return False, f"Error selecting folder: {exc}"
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass


def _uid_validity(conn: imaplib.IMAP4) -> int | None:
    """UIDVALIDITY reported by the last SELECT, if the server sent one."""
    try:
        _, data = conn.response("UIDVALIDITY")
        if data and data[0] is not None:
            return int(data[0])
    except (ValueError, TypeError):
        pass
    return None


def _message_size(msg_data: list) -> int | None:
    for item in msg_data:
        for piece in item if isinstance(item, tuple) else (item,):
            if isinstance(piece, (bytes, bytearray)):
                match = _SIZE_RE.search(piece)
                if match:
                    return int(match.group(1))
    return None


def fetch_new_emails(
    host: str,
    port: int,
    username: str,
    password: str,
    use_ssl: bool,
    folder: str,
    last_seen_uid: int | None,
    limit: int = 25,
    uid_validity: int | None = None,
    *,
    oauth_token: str | None = None,
) -> tuple[list[FetchedEmail], int | None, int | None]:
    """Fetch emails with UID greater than last_seen_uid.

    Returns (emails, max_uid, uid_validity). If the folder's UIDVALIDITY no
    longer matches the one passed in, the old UIDs mean nothing, so the
    cursor is ignored and the most recent mail is fetched as on a first sync.
    """
    conn = _connect(host, port, username, password, use_ssl, oauth_token=oauth_token)
    results: list[FetchedEmail] = []
    try:
        status, _ = conn.select(folder, readonly=True)
        if status != "OK":
            return [], last_seen_uid, uid_validity

        current_validity = _uid_validity(conn)
        if (
            uid_validity is not None
            and current_validity is not None
            and current_validity != uid_validity
        ):
            last_seen_uid = None
        max_uid = last_seen_uid

        if last_seen_uid:
            search_criteria = f"UID {last_seen_uid + 1}:*"
        else:
            search_criteria = "ALL"
        status, data = conn.uid("search", None, search_criteria)
        if status != "OK" or not data or not data[0]:
            return [], last_seen_uid, current_validity

        uids = [int(x) for x in data[0].split()]
        if last_seen_uid is None:
            # First sync: seed from the most recent mail only.
            uids = uids[-limit:]
        else:
            # Take the OLDEST unseen mail. The caller advances the cursor past
            # whatever we return, so taking the newest would silently skip
            # everything in between whenever more than `limit` mails arrived.
            uids = uids[:limit]

        for uid in uids:
            if last_seen_uid is not None and uid <= last_seen_uid:
                continue
            # PEEK so a read-only sync never marks mail as \Seen.
            status, msg_data = conn.uid(
                "fetch", str(uid), f"(RFC822.SIZE BODY.PEEK[]<0.{MAX_FETCH_BYTES}>)"
            )
            if status != "OK" or not msg_data or not msg_data[0]:
                continue
            raw = msg_data[0][1] if isinstance(msg_data[0], tuple) else None
            if not isinstance(raw, (bytes, bytearray)):
                continue
            size = _message_size(msg_data)
            if size is not None and size > MAX_FETCH_BYTES:
                logger.info(
                    "uid=%s is %s bytes; analyzing only the first %s",
                    uid, size, MAX_FETCH_BYTES,
                )
            msg = email.message_from_bytes(raw)
            received: datetime | None = None
            if msg.get("Date"):
                try:
                    received = parsedate_to_datetime(msg["Date"])
                    if received and received.tzinfo:
                        received = received.astimezone(timezone.utc).replace(tzinfo=None)
                except Exception:  # noqa: BLE001
                    received = None
            results.append(
                FetchedEmail(
                    uid=uid,
                    message_id=_decode(msg.get("Message-ID")),
                    subject=_decode(msg.get("Subject")),
                    sender=_decode(msg.get("From")),
                    received_at=received,
                    body=_extract_body(msg),
                )
            )
            max_uid = uid if max_uid is None else max(max_uid, uid)

        return results, max_uid, current_validity
    finally:
        try:
            conn.logout()
        except Exception:  # noqa: BLE001
            pass
