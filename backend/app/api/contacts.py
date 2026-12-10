from __future__ import annotations

from email.utils import parseaddr

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Application, ApplicationContact, Contact, Suggestion
from ..schemas import (
    ApplicationContactOut,
    ContactCreate,
    ContactDetailOut,
    ContactLinkedApplicationOut,
    ContactLinkIn,
    ContactLinkUpdate,
    ContactOut,
    ContactPageOut,
    ContactSuggestionConfirmIn,
    ContactSuggestionConfirmOut,
    ContactSuggestionOut,
    ContactUpdate,
    MessageOut,
)

router = APIRouter(prefix="/api/contacts", tags=["contacts"])
# Contacts as seen from an application; mounted under /api/applications.
application_router = APIRouter(prefix="/api/applications", tags=["contacts"])

# Automated senders are never people worth keeping as contacts.
_AUTOMATED_LOCAL_PARTS = (
    "noreply",
    "no-reply",
    "no_reply",
    "donotreply",
    "do-not-reply",
    "do_not_reply",
    "notification",
    "notifications",
    "mailer-daemon",
    "postmaster",
)


def _escape_like(text: str) -> str:
    """Match % and _ literally rather than as wildcards."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _counts(db: Session, contact_ids: list[int]) -> dict[int, int]:
    if not contact_ids:
        return {}
    rows = db.execute(
        select(ApplicationContact.contact_id, func.count())
        .where(ApplicationContact.contact_id.in_(contact_ids))
        .group_by(ApplicationContact.contact_id)
    ).all()
    return {cid: n for cid, n in rows}


def _contact_out(contact: Contact, count: int) -> ContactOut:
    out = ContactOut.model_validate(contact)
    out.application_count = count
    return out


def _get_contact(db: Session, contact_id: int) -> Contact:
    contact = db.get(Contact, contact_id)
    if contact is None:
        raise HTTPException(status_code=404, detail="Contact not found")
    return contact


def _find_by_email(db: Session, email: str, exclude_id: int | None = None) -> Contact | None:
    stmt = select(Contact).where(func.lower(Contact.email) == email.lower())
    if exclude_id is not None:
        stmt = stmt.where(Contact.id != exclude_id)
    return db.execute(stmt.limit(1)).scalar_one_or_none()


def _detail_out(db: Session, contact: Contact) -> ContactDetailOut:
    rows = db.execute(
        select(ApplicationContact, Application)
        .join(Application, Application.id == ApplicationContact.application_id)
        .where(ApplicationContact.contact_id == contact.id)
        .order_by(Application.updated_at.desc(), Application.id.desc())
    ).all()
    apps = [
        ContactLinkedApplicationOut(
            application_id=app.id,
            company=app.company,
            title=app.title,
            status=app.status,
            relationship=link.relationship_label,
        )
        for link, app in rows
    ]
    out = ContactDetailOut.model_validate(contact)
    out.application_count = len(apps)
    out.applications = apps
    return out


# ---------- Contacts CRUD ----------
@router.get("", response_model=ContactPageOut)
def list_contacts(
    search: str | None = Query(None),
    company: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> ContactPageOut:
    """List contacts by name, with a total for paging."""
    stmt = select(Contact)
    if search and search.strip():
        like = f"%{_escape_like(search.strip())}%"
        stmt = stmt.where(
            or_(
                Contact.name.ilike(like, escape="\\"),
                Contact.email.ilike(like, escape="\\"),
                Contact.company.ilike(like, escape="\\"),
                Contact.role.ilike(like, escape="\\"),
            )
        )
    if company and company.strip():
        stmt = stmt.where(
            Contact.company.ilike(f"%{_escape_like(company.strip())}%", escape="\\")
        )
    total = db.execute(select(func.count()).select_from(stmt.subquery())).scalar_one()
    # id breaks name ties so pages don't overlap or skip rows.
    rows = list(
        db.execute(
            stmt.order_by(func.lower(Contact.name), Contact.id).offset(offset).limit(limit)
        ).scalars()
    )
    counts = _counts(db, [c.id for c in rows])
    return ContactPageOut(
        items=[_contact_out(c, counts.get(c.id, 0)) for c in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=ContactOut, status_code=201)
def create_contact(payload: ContactCreate, db: Session = Depends(get_db)) -> ContactOut:
    if payload.email and _find_by_email(db, payload.email) is not None:
        raise HTTPException(status_code=409, detail="A contact with this email already exists")
    contact = Contact(**payload.model_dump())
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return _contact_out(contact, 0)


# Declared before /{contact_id} so "suggestions" isn't parsed as an id.
@router.get("/suggestions", response_model=list[ContactSuggestionOut])
def suggest_contacts(db: Session = Depends(get_db)) -> list[ContactSuggestionOut]:
    """Preview people found in application emails. Creates nothing."""
    return _build_suggestions(db)


@router.post("/suggestions/confirm", response_model=ContactSuggestionConfirmOut)
def confirm_contact_suggestions(
    payload: ContactSuggestionConfirmIn, db: Session = Depends(get_db)
) -> ContactSuggestionConfirmOut:
    """Create/link only the suggestions the user ticked."""
    wanted = {i for item in payload.items for i in item.application_ids}
    known = set(
        db.execute(select(Application.id).where(Application.id.in_(wanted))).scalars()
    )
    if wanted - known:
        raise HTTPException(status_code=404, detail="Application not found")

    created = linked = 0
    for item in payload.items:
        contact = _find_by_email(db, item.email)
        if contact is None:
            contact = Contact(name=item.name, email=item.email, company=item.company)
            db.add(contact)
            db.flush()
            created += 1
        for app_id in dict.fromkeys(item.application_ids):
            if db.get(ApplicationContact, (app_id, contact.id)) is None:
                db.add(
                    ApplicationContact(
                        application_id=app_id,
                        contact_id=contact.id,
                        relationship_label=item.relationship,
                    )
                )
                db.flush()
                linked += 1
    db.commit()
    return ContactSuggestionConfirmOut(created=created, linked=linked)


@router.get("/{contact_id}", response_model=ContactDetailOut)
def get_contact(contact_id: int, db: Session = Depends(get_db)) -> ContactDetailOut:
    return _detail_out(db, _get_contact(db, contact_id))


@router.patch("/{contact_id}", response_model=ContactDetailOut)
def update_contact(
    contact_id: int, payload: ContactUpdate, db: Session = Depends(get_db)
) -> ContactDetailOut:
    contact = _get_contact(db, contact_id)
    data = payload.model_dump(exclude_unset=True)
    email = data.get("email")
    if email and _find_by_email(db, email, exclude_id=contact.id) is not None:
        raise HTTPException(status_code=409, detail="A contact with this email already exists")
    for key, value in data.items():
        setattr(contact, key, value)
    db.commit()
    db.refresh(contact)
    return _detail_out(db, contact)


@router.delete("/{contact_id}", response_model=MessageOut)
def delete_contact(contact_id: int, db: Session = Depends(get_db)) -> MessageOut:
    contact = _get_contact(db, contact_id)
    db.delete(contact)  # links go with it (cascade)
    db.commit()
    return MessageOut(message="Contact deleted")


# ---------- Links ----------
@router.post("/{contact_id}/applications", response_model=ContactDetailOut)
def link_application(
    contact_id: int, payload: ContactLinkIn, db: Session = Depends(get_db)
) -> ContactDetailOut:
    """Link a contact to an application, or change the label if already linked."""
    contact = _get_contact(db, contact_id)
    if db.get(Application, payload.application_id) is None:
        raise HTTPException(status_code=404, detail="Application not found")
    key = (payload.application_id, contact.id)
    link = db.get(ApplicationContact, key)
    if link is not None:
        link.relationship_label = payload.relationship
    else:
        db.add(
            ApplicationContact(
                application_id=key[0],
                contact_id=key[1],
                relationship_label=payload.relationship,
            )
        )
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request linked the same pair first; it already exists.
        db.rollback()
    return _detail_out(db, contact)


@router.patch("/{contact_id}/applications/{app_id}", response_model=ContactDetailOut)
def relabel_link(
    contact_id: int,
    app_id: int,
    payload: ContactLinkUpdate,
    db: Session = Depends(get_db),
) -> ContactDetailOut:
    contact = _get_contact(db, contact_id)
    link = db.get(ApplicationContact, (app_id, contact_id))
    if link is None:
        raise HTTPException(status_code=404, detail="Contact is not linked to this application")
    link.relationship_label = payload.relationship
    db.commit()
    return _detail_out(db, contact)


@router.delete("/{contact_id}/applications/{app_id}", response_model=ContactDetailOut)
def unlink_application(
    contact_id: int, app_id: int, db: Session = Depends(get_db)
) -> ContactDetailOut:
    """Unlink; idempotent. The contact itself is kept."""
    contact = _get_contact(db, contact_id)
    link = db.get(ApplicationContact, (app_id, contact_id))
    if link is not None:
        db.delete(link)
        db.commit()
    return _detail_out(db, contact)


@application_router.get("/{app_id}/contacts", response_model=list[ApplicationContactOut])
def list_application_contacts(
    app_id: int, db: Session = Depends(get_db)
) -> list[ApplicationContactOut]:
    if db.get(Application, app_id) is None:
        raise HTTPException(status_code=404, detail="Application not found")
    rows = db.execute(
        select(ApplicationContact, Contact)
        .join(Contact, Contact.id == ApplicationContact.contact_id)
        .where(ApplicationContact.application_id == app_id)
        .order_by(ApplicationContact.created_at, Contact.id)
    ).all()
    counts = _counts(db, [c.id for _, c in rows])
    return [
        ApplicationContactOut(
            contact=_contact_out(c, counts.get(c.id, 0)),
            relationship=link.relationship_label,
        )
        for link, c in rows
    ]


# ---------- Auto-suggest ----------
def _parse_sender(raw: str | None) -> tuple[str, str] | None:
    """(display name, lowercased address) for a person; None for junk or automated."""
    name, address = parseaddr(raw or "")
    address = address.strip().lower()
    if "@" not in address or " " in address:
        return None
    local = address.split("@", 1)[0]
    if local in _AUTOMATED_LOCAL_PARTS or local.startswith(("noreply", "no-reply")):
        return None
    return name.strip().strip("\"'"), address


def _fallback_name(address: str) -> str:
    local = address.split("@", 1)[0]
    words = [w for w in local.replace("_", ".").replace("-", ".").split(".") if w]
    return " ".join(w.capitalize() for w in words) or address


def _build_suggestions(db: Session) -> list[ContactSuggestionOut]:
    # address -> {"name": display name, "apps": {application id: company}}
    found: dict[str, dict] = {}

    def note(raw: str | None, app: Application) -> None:
        parsed = _parse_sender(raw)
        if parsed is None:
            return
        name, address = parsed
        entry = found.setdefault(address, {"name": "", "apps": {}})
        entry["name"] = entry["name"] or name
        entry["apps"].setdefault(app.id, app.company)

    apps = {a.id: a for a in db.execute(select(Application)).scalars()}
    for app in apps.values():
        note(app.contact_email, app)
    senders = db.execute(
        select(Suggestion.application_id, Suggestion.email_sender).where(
            Suggestion.application_id.is_not(None), Suggestion.email_sender.is_not(None)
        )
    ).all()
    for app_id, sender in senders:
        if app_id in apps:
            note(sender, apps[app_id])

    if not found:
        return []
    existing = {
        (c.email or "").lower(): c.id
        for c in db.execute(select(Contact).where(Contact.email.is_not(None))).scalars()
    }
    linked = set(
        tuple(r)
        for r in db.execute(
            select(ApplicationContact.application_id, ApplicationContact.contact_id)
        ).all()
    )

    out: list[ContactSuggestionOut] = []
    for address, entry in found.items():
        contact_id = existing.get(address)
        app_ids = [a for a in sorted(entry["apps"]) if (a, contact_id) not in linked]
        if not app_ids:
            continue  # already linked everywhere it was seen
        out.append(
            ContactSuggestionOut(
                email=address,
                name=entry["name"] or _fallback_name(address),
                company=entry["apps"][app_ids[0]] or None,
                application_ids=app_ids,
                existing_contact_id=contact_id,
            )
        )
    out.sort(key=lambda s: (s.name.lower(), s.email))
    return out
