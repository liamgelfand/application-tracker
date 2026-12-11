from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import delete, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.orm.attributes import flag_modified

from ..db import get_db
from ..models import (
    Application,
    ApplicationContact,
    ApplicationStatus,
    Contact,
    DismissedDuplicate,
    EventSource,
    ProcessedEmail,
    StatusEvent,
    Suggestion,
    Tag,
    application_tags,
)
from ..schemas import (
    ApplicationCreate,
    ApplicationDetailOut,
    ApplicationOut,
    ApplicationUpdate,
    BulkEditIn,
    BulkEditOut,
    DismissedDuplicateOut,
    DuplicateGroupOut,
    DuplicatePairIn,
    EmailActivityOut,
    FollowUpDraftIn,
    FollowUpDraftOut,
    FollowUpReminderOut,
    MergeApplicationsIn,
    MessageOut,
    ResearchApplyIn,
    ResearchFieldDiff,
    ResearchProposalOut,
    ResearchRequest,
    ResumeTailoringOut,
    StatusEventOut,
    TagOut,
)
from ..services import research
from ..services.follow_up_draft import build_draft
from ..services.llm.service import LLMError, LLMNotConfigured
from ..services.follow_ups import due_follow_ups
from ..services.resume_tailor import build_tailoring
from ..services.settings_service import get_resume_text
from ..services.suggestion_service import is_placeholder_title, normalize_label

router = APIRouter(prefix="/api/applications", tags=["applications"])

EXPORT_FIELDS = [
    "company",
    "title",
    "location",
    "url",
    "source",
    "salary",
    "status",
    "skills",
    "notes",
    "contact_email",
    "job_id",
    "date_applied",
    "description",
]

_MAX_IMPORT_BYTES = 10 * 1024 * 1024


def _escape_like(value: str) -> str:
    """Make %, _ and the escape char itself match literally in a LIKE pattern."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("", response_model=list[ApplicationOut])
def list_applications(
    status: ApplicationStatus | None = None,
    search: str | None = Query(None, max_length=200),
    tag_id: list[int] = Query(default=[], max_length=20),
    limit: int | None = Query(None, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
) -> list[Application]:
    """List applications, newest activity first. Unpaged unless `limit` is set."""
    stmt = select(Application).options(selectinload(Application.tags))
    if status is not None:
        stmt = stmt.where(Application.status == status)
    if search:
        like = f"%{_escape_like(search)}%"
        stmt = stmt.where(
            or_(
                Application.company.ilike(like, escape="\\"),
                Application.title.ilike(like, escape="\\"),
                Application.location.ilike(like, escape="\\"),
            )
        )
    # Every requested tag must be present (AND), one subquery per tag.
    for tid in set(tag_id):
        stmt = stmt.where(
            Application.id.in_(
                select(application_tags.c.application_id).where(
                    application_tags.c.tag_id == tid
                )
            )
        )
    # id breaks updated_at ties so pages don't overlap or skip rows.
    stmt = stmt.order_by(Application.updated_at.desc(), Application.id.desc())
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    return list(db.execute(stmt).scalars().all())


@router.post("", response_model=ApplicationOut, status_code=201)
def create_application(
    payload: ApplicationCreate, db: Session = Depends(get_db)
) -> Application:
    app = Application(**payload.model_dump())
    db.add(app)
    db.flush()
    db.add(
        StatusEvent(
            application_id=app.id,
            from_status=None,
            to_status=app.status,
            note="Application created",
            source=EventSource.manual,
        )
    )
    db.commit()
    db.refresh(app)
    return app


@router.get("/export")
def export_applications(
    format: str = Query("csv", pattern="^(csv|json)$"),
    db: Session = Depends(get_db),
) -> Response:
    apps = db.execute(
        select(Application).order_by(Application.created_at.asc())
    ).scalars().all()

    def _value(app: Application, field: str) -> str:
        val = getattr(app, field)
        if isinstance(val, ApplicationStatus):
            return val.value
        if isinstance(val, datetime):
            return val.isoformat()
        return "" if val is None else str(val)

    stamp = datetime.now().strftime("%Y%m%d")
    if format == "json":
        payload = [{f: _value(a, f) for f in EXPORT_FIELDS} for a in apps]
        return Response(
            content=json.dumps(payload, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f"attachment; filename=applications-{stamp}.json"
            },
        )

    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_FIELDS)
    writer.writeheader()
    for a in apps:
        writer.writerow({f: _value(a, f) for f in EXPORT_FIELDS})
    return Response(
        content=buffer.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=applications-{stamp}.csv"
        },
    )


def _coerce_status(value: str | None) -> ApplicationStatus | None:
    """Parse a status; None when it is set but not one we know."""
    if not value or not value.strip():
        return ApplicationStatus.saved
    try:
        return ApplicationStatus(value.strip().lower())
    except ValueError:
        return None


def _import_key(
    company: str, title: str, job_id: str | None, date_applied: datetime | None
) -> tuple:
    """What makes an imported row the same application as an existing one."""
    if date_applied is not None:
        # SQLite hands datetimes back naive; compare like with like.
        date_applied = date_applied.replace(tzinfo=None)
    return (company, title, (job_id or "").strip(), date_applied)


def _coerce_date(value: str | None) -> datetime | None:
    if not value:
        return None
    for parse in (datetime.fromisoformat,):
        try:
            return parse(value)
        except ValueError:
            continue
    return None


def _normalize_company(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


# Too generic to safely substring-match against all inbox subjects.
_GENERIC_COMPANY_MATCH = {
    "entry",
    "level",
    "software",
    "engineer",
    "intern",
    "new",
    "grad",
    "team",
    "careers",
    "jobs",
    "hr",
    "talent",
}


def _related_emails(db: Session, app: Application) -> list[EmailActivityOut]:
    items: list[EmailActivityOut] = []
    suggestions = db.execute(
        select(Suggestion)
        .where(Suggestion.application_id == app.id)
        .order_by(Suggestion.created_at.desc())
    ).scalars().all()
    for s in suggestions:
        items.append(
            EmailActivityOut(
                id=s.id,
                kind="suggestion",
                subject=s.email_subject,
                sender=s.email_sender,
                snippet=s.email_snippet,
                summary=s.summary,
                suggestion_status=s.status,
                is_job_related=True,
                created_at=s.created_at,
            )
        )

    # Fuzzy inbox match only for distinctive company names (never "Entry").
    norm = _normalize_company(app.company or "")
    if norm and len(norm) >= 5 and norm not in _GENERIC_COMPANY_MATCH:
        # Coarse SQL prefilter: the company's alphanumeric chunks in order, so
        # "AT&T" -> "%AT%T%". The token check below makes the final call.
        chunks = re.findall(r"[A-Za-z0-9]+", app.company or "")
        pattern = "%" + "%".join(chunks) + "%"
        recent = db.execute(
            select(ProcessedEmail)
            .where(
                ProcessedEmail.is_job_related.is_(True),
                or_(
                    ProcessedEmail.subject.ilike(pattern),
                    ProcessedEmail.sender.ilike(pattern),
                ),
            )
            .order_by(ProcessedEmail.created_at.desc())
            .limit(200)
        ).scalars().all()
        seen_subjects = {
            (i.subject or "").strip().lower() for i in items if i.subject
        }
        # Prefer whole-token match so "entry" doesn't hit "entry-level" spam.
        token = re.compile(rf"\b{re.escape(norm)}\b", re.IGNORECASE)
        for pe in recent:
            blob = f"{pe.subject or ''} {pe.sender or ''}"
            if not token.search(_normalize_company(blob)) and not token.search(blob):
                continue
            key = (pe.subject or "").strip().lower()
            if key and key in seen_subjects:
                continue
            items.append(
                EmailActivityOut(
                    id=pe.id,
                    kind="processed_email",
                    subject=pe.subject,
                    sender=pe.sender,
                    snippet=None,
                    summary=None,
                    suggestion_status=None,
                    is_job_related=pe.is_job_related,
                    created_at=pe.created_at,
                )
            )
            if key:
                seen_subjects.add(key)

    items.sort(key=lambda x: x.created_at, reverse=True)
    return items[:40]


def _detail_out(db: Session, app: Application) -> ApplicationDetailOut:
    return ApplicationDetailOut(
        id=app.id,
        company=app.company,
        title=app.title,
        location=app.location,
        url=app.url,
        source=app.source,
        salary=app.salary,
        status=app.status,
        description=app.description,
        skills=app.skills,
        notes=app.notes,
        contact_email=app.contact_email,
        job_id=app.job_id,
        date_applied=app.date_applied,
        tags=[TagOut.model_validate(t) for t in app.tags],
        created_at=app.created_at,
        updated_at=app.updated_at,
        events=[StatusEventOut.model_validate(e) for e in (app.events or [])],
        related_emails=_related_emails(db, app),
    )


@router.get("/reminders", response_model=list[FollowUpReminderOut])
def list_follow_up_reminders(db: Session = Depends(get_db)) -> list[FollowUpReminderOut]:
    """Applications awaiting a reply longer than their stage's follow-up window."""
    return [
        FollowUpReminderOut.model_validate(
            {
                **ApplicationOut.model_validate(app).model_dump(),
                "days_waiting": days,
                "threshold_days": threshold,
            }
        )
        for app, days, threshold in due_follow_ups(db)
    ]


@router.post("/{app_id}/dismiss-follow-up", response_model=MessageOut)
def dismiss_follow_up(app_id: int, db: Session = Depends(get_db)) -> MessageOut:
    """Hide this application's follow-up reminder until it changes again."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    app.follow_up_dismissed_at = app.updated_at
    # Re-assign updated_at so the onupdate hook doesn't bump it and undo the dismissal.
    flag_modified(app, "updated_at")
    db.commit()
    return MessageOut(message="Follow-up dismissed")


@router.post("/{app_id}/follow-up-draft", response_model=FollowUpDraftOut)
def follow_up_draft(
    app_id: int, payload: FollowUpDraftIn | None = None, db: Session = Depends(get_db)
) -> FollowUpDraftOut:
    """Draft a follow-up email. Nothing is sent; the UI offers copy / mailto."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    contact = None
    contact_id = payload.contact_id if payload else None
    if contact_id is not None:
        contact = db.get(Contact, contact_id)
        if contact is None:
            raise HTTPException(status_code=404, detail="Contact not found")
    return build_draft(db, app, contact)


@router.post("/{app_id}/resume-tailoring", response_model=ResumeTailoringOut)
def resume_tailoring(app_id: int, db: Session = Depends(get_db)) -> ResumeTailoringOut:
    """Keyword gaps, bullet rewrites and a cover-letter draft. For copying only."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    resume = get_resume_text(db)
    if not resume:
        raise HTTPException(status_code=400, detail="Add your resume in Settings first")
    if not (app.description or app.skills):
        raise HTTPException(
            status_code=400, detail="This application has no description or skills to compare"
        )
    return build_tailoring(db, app, resume)


@router.post("/{app_id}/research", response_model=ResearchProposalOut)
def research_application(
    app_id: int, payload: ResearchRequest | None = None, db: Session = Depends(get_db)
) -> ResearchProposalOut:
    """Fetch the listing and propose fields to fill. Changes nothing by itself."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    payload = payload or ResearchRequest()
    url = (payload.url or "").strip() or (app.url or "").strip()
    if not url:
        raise HTTPException(
            status_code=400, detail="No listing URL on this application; paste one to research"
        )
    try:
        parsed, final_url = research.research_url(db, url)
    except research.ResearchError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    except LLMNotConfigured as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    fields, diff = research.build_proposal(app, parsed, final_url, overwrite=payload.overwrite)
    return ResearchProposalOut(
        source_url=final_url,
        fields=fields,
        diff=[ResearchFieldDiff(**d) for d in diff],
    )


@router.post("/{app_id}/research/apply", response_model=ApplicationDetailOut)
def apply_research(
    app_id: int, payload: ResearchApplyIn, db: Session = Depends(get_db)
) -> ApplicationDetailOut:
    """Write the fields the user accepted from a research proposal."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    unknown = set(payload.fields) - set(research.RESEARCH_FIELDS)
    if unknown:
        raise HTTPException(
            status_code=400, detail=f"Cannot apply research to: {', '.join(sorted(unknown))}"
        )

    applied: list[str] = []
    for field in research.RESEARCH_FIELDS:
        if field not in payload.fields:
            continue
        value = research.clean_value(field, payload.fields[field])
        if value is None:
            continue
        # Never overwrite user data unless they explicitly ticked overwrite.
        if not payload.overwrite and not research.is_empty_field(app, field):
            continue
        if (getattr(app, field) or "").strip() == value:
            continue
        setattr(app, field, value)
        applied.append(field)

    if applied:
        source = f" from {payload.source_url}" if payload.source_url else ""
        db.add(
            StatusEvent(
                application_id=app.id,
                from_status=app.status,
                to_status=app.status,
                note=f"Research filled {', '.join(applied)}{source}",
                source=EventSource.system,
            )
        )
        db.commit()
        db.refresh(app)
    return _detail_out(db, app)


def _title_overlap(a: str, b: str) -> float:
    """Jaccard overlap of title words, after stripping boilerplate."""
    ta = {w for w in normalize_label(a).split() if len(w) > 1}
    tb = {w for w in normalize_label(b).split() if len(w) > 1}
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


@router.get("/duplicates", response_model=list[DuplicateGroupOut])
def list_duplicate_candidates(db: Session = Depends(get_db)) -> list[DuplicateGroupOut]:
    """Applications that look like one posting recorded twice.

    Deliberately conservative: several genuinely different reqs at the same
    employer are normal, so rows whose job ids disagree are never paired, and
    titles must overlap heavily to be suggested.
    """
    apps = list(db.execute(select(Application)).scalars().all())
    dismissed = {
        (low, high)
        for low, high in db.execute(
            select(DismissedDuplicate.low_id, DismissedDuplicate.high_id)
        ).all()
    }
    by_company: dict[str, list[Application]] = {}
    for app in apps:
        key = normalize_label(app.company)
        if key:
            by_company.setdefault(key, []).append(app)

    groups: list[DuplicateGroupOut] = []
    for company_apps in by_company.values():
        if len(company_apps) < 2:
            continue
        for i, first in enumerate(company_apps):
            for second in company_apps[i + 1 :]:
                if _pair_key(first.id, second.id) in dismissed:
                    continue  # user said these are genuinely different
                jid_a = (first.job_id or "").strip()
                jid_b = (second.job_id or "").strip()
                if jid_a and jid_b and jid_a != jid_b:
                    continue  # different requisitions at the same employer
                if jid_a and jid_b and jid_a == jid_b:
                    reason = f"Same job id {jid_a}"
                elif is_placeholder_title(first.title) or is_placeholder_title(
                    second.title
                ):
                    reason = "One row has no role title yet"
                elif _title_overlap(first.title, second.title) >= 0.7:
                    reason = "Nearly identical role titles"
                else:
                    continue
                groups.append(
                    DuplicateGroupOut(
                        company=first.company,
                        reason=reason,
                        applications=[
                            ApplicationOut.model_validate(first),
                            ApplicationOut.model_validate(second),
                        ],
                    )
                )
    return groups


def _pair_key(a: int, b: int) -> tuple[int, int]:
    return (a, b) if a < b else (b, a)


def _forget_dismissals(db: Session, app_id: int) -> None:
    """Drop dismissals naming an application that is about to disappear.

    SQLite reuses the highest rowid after a delete, so a stale row could
    otherwise silently hide a future, unrelated pair.
    """
    db.execute(
        delete(DismissedDuplicate).where(
            or_(DismissedDuplicate.low_id == app_id, DismissedDuplicate.high_id == app_id)
        )
    )


def _move_contact_links(db: Session, source_id: int, target_id: int) -> None:
    """Re-point a merged application's contacts at the target, then drop the rest.

    A contact already linked to the target keeps the target's label.
    """
    already = set(
        db.execute(
            select(ApplicationContact.contact_id).where(
                ApplicationContact.application_id == target_id
            )
        ).scalars()
    )
    for link in db.execute(
        select(ApplicationContact).where(ApplicationContact.application_id == source_id)
    ).scalars():
        if link.contact_id in already:
            db.delete(link)
        else:
            db.add(
                ApplicationContact(
                    application_id=target_id,
                    contact_id=link.contact_id,
                    relationship_label=link.relationship_label,
                )
            )
            db.delete(link)
    db.flush()


@router.get("/duplicates/dismissed", response_model=list[DismissedDuplicateOut])
def list_dismissed_duplicates(db: Session = Depends(get_db)) -> list[DismissedDuplicateOut]:
    rows = db.execute(
        select(DismissedDuplicate).order_by(
            DismissedDuplicate.created_at.desc(), DismissedDuplicate.id.desc()
        )
    ).scalars().all()
    ids = {i for r in rows for i in (r.low_id, r.high_id)}
    apps = {
        a.id: a
        for a in db.execute(select(Application).where(Application.id.in_(ids))).scalars()
    }
    out: list[DismissedDuplicateOut] = []
    for r in rows:
        low, high = apps.get(r.low_id), apps.get(r.high_id)
        if low is None or high is None:
            continue  # orphaned row; never surface a pair we can't name
        out.append(
            DismissedDuplicateOut(
                low_id=r.low_id,
                high_id=r.high_id,
                created_at=r.created_at,
                applications=[
                    ApplicationOut.model_validate(low),
                    ApplicationOut.model_validate(high),
                ],
            )
        )
    return out


@router.post("/duplicates/dismiss", response_model=DismissedDuplicateOut)
def dismiss_duplicate(
    payload: DuplicatePairIn, db: Session = Depends(get_db)
) -> DismissedDuplicate:
    """Stop suggesting this pair. Idempotent and order-independent."""
    if payload.first_id == payload.second_id:
        raise HTTPException(status_code=400, detail="A pair needs two different applications")
    low, high = _pair_key(payload.first_id, payload.second_id)
    if db.get(Application, low) is None or db.get(Application, high) is None:
        raise HTTPException(status_code=404, detail="Application not found")

    stmt = select(DismissedDuplicate).where(
        DismissedDuplicate.low_id == low, DismissedDuplicate.high_id == high
    )
    existing = db.execute(stmt).scalar_one_or_none()
    if existing is not None:
        return existing
    row = DismissedDuplicate(low_id=low, high_id=high)
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        # A concurrent request inserted the same pair first.
        db.rollback()
        return db.execute(stmt).scalar_one()
    db.refresh(row)
    return row


@router.delete("/duplicates/dismissed/{first_id}/{second_id}", response_model=MessageOut)
def restore_duplicate(
    first_id: int, second_id: int, db: Session = Depends(get_db)
) -> MessageOut:
    """Undo a dismissal so the pair can be suggested again. Idempotent."""
    low, high = _pair_key(first_id, second_id)
    db.execute(
        delete(DismissedDuplicate).where(
            DismissedDuplicate.low_id == low, DismissedDuplicate.high_id == high
        )
    )
    db.commit()
    return MessageOut(message="Duplicate suggestion restored")


@router.post("/merge", response_model=ApplicationDetailOut)
def merge_applications(
    payload: MergeApplicationsIn, db: Session = Depends(get_db)
) -> ApplicationDetailOut:
    """Merge source into target: move events/suggestions, enrich fields, delete source."""
    if payload.source_id == payload.target_id:
        raise HTTPException(status_code=400, detail="Cannot merge an application into itself")
    source = db.get(Application, payload.source_id)
    target = db.get(Application, payload.target_id)
    if source is None or target is None:
        raise HTTPException(status_code=404, detail="Application not found")

    for tag in list(source.tags):
        if tag not in target.tags:
            target.tags.append(tag)
    for event in list(source.events):
        event.application_id = target.id
    for suggestion in list(source.suggestions):
        suggestion.application_id = target.id
    for interview in list(source.interviews):
        # Via the relationship, so deleting source doesn't cascade to them.
        interview.application = target
    for offer in list(source.offers):
        offer.application = target
    _move_contact_links(db, source.id, target.id)

    # Prefer non-placeholder title/company and fill empty optional fields.
    if (not target.title or target.title.lower() == "unknown") and source.title:
        target.title = source.title
    if source.job_id and not target.job_id:
        target.job_id = source.job_id
    # "Ghosted" records an absence of news, so any real outcome on the other
    # row outranks it regardless of which way round the merge was done.
    if target.status == ApplicationStatus.ghosted and source.status != ApplicationStatus.ghosted:
        target.status = source.status
    if source.location and not target.location:
        target.location = source.location
    if source.url and not target.url:
        target.url = source.url
    if source.salary and not target.salary:
        target.salary = source.salary
    if source.notes:
        target.notes = (
            f"{target.notes}\n\n--- merged ---\n{source.notes}".strip()
            if target.notes
            else source.notes
        )
    if source.description and not target.description:
        target.description = source.description
    if source.skills and not target.skills:
        target.skills = source.skills
    if source.contact_email and not target.contact_email:
        target.contact_email = source.contact_email
    if source.date_applied and (
        not target.date_applied or source.date_applied < target.date_applied
    ):
        target.date_applied = source.date_applied

    db.add(
        StatusEvent(
            application_id=target.id,
            from_status=target.status,
            to_status=target.status,
            note=f"Merged application #{source.id} ({source.company} — {source.title})",
            source=EventSource.system,
        )
    )
    _forget_dismissals(db, source.id)
    db.delete(source)
    db.commit()
    db.refresh(target)
    return _detail_out(db, target)


@router.post("/import", response_model=MessageOut)
async def import_applications(
    file: UploadFile = File(...), db: Session = Depends(get_db)
) -> MessageOut:
    data_bytes = await file.read(_MAX_IMPORT_BYTES + 1)
    if len(data_bytes) > _MAX_IMPORT_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Import file is larger than {_MAX_IMPORT_BYTES // (1024 * 1024)} MB",
        )
    raw = data_bytes.decode("utf-8-sig", errors="replace")
    filename = (file.filename or "").lower()

    rows: list[dict] = []
    if filename.endswith(".json") or raw.lstrip().startswith(("[", "{")):
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Invalid JSON: {exc}") from exc
        rows = data if isinstance(data, list) else [data]
    else:
        rows = list(csv.DictReader(io.StringIO(raw)))

    existing = {
        _import_key(a.company, a.title, a.job_id, a.date_applied)
        for a in db.execute(select(Application)).scalars()
    }

    imported = 0
    duplicates = 0
    unknown_status = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        company = (row.get("company") or "").strip()
        title = (row.get("title") or "").strip()
        if not company and not title:
            continue
        company = company or "Unknown"
        title = title or "Unknown"
        job_id = (row.get("job_id") or "").strip() or None
        date_applied = _coerce_date(row.get("date_applied"))
        key = _import_key(company, title, job_id, date_applied)
        # Only rows already saved count: repeats within one file may be
        # genuinely different (e.g. same role in two cities).
        if key in existing:
            duplicates += 1
            continue

        status = _coerce_status(row.get("status"))
        if status is None:
            unknown_status += 1
            status = ApplicationStatus.saved
        app = Application(
            company=company,
            title=title,
            location=(row.get("location") or None),
            url=(row.get("url") or None),
            source=(row.get("source") or None),
            salary=(row.get("salary") or None),
            status=status,
            skills=(row.get("skills") or None),
            notes=(row.get("notes") or None),
            contact_email=(row.get("contact_email") or None),
            job_id=job_id,
            date_applied=date_applied,
            description=(row.get("description") or None),
        )
        db.add(app)
        db.flush()
        db.add(
            StatusEvent(
                application_id=app.id,
                from_status=None,
                to_status=app.status,
                note="Imported",
                source=EventSource.system,
            )
        )
        imported += 1

    db.commit()
    message = f"Imported {imported} application(s)."
    if duplicates:
        message += f" Skipped {duplicates} duplicate(s) already in your list."
    if unknown_status:
        message += (
            f" {unknown_status} row(s) had an unrecognized status and were set to Saved."
        )
    return MessageOut(message=message)


@router.post("/bulk", response_model=BulkEditOut)
def bulk_edit(payload: BulkEditIn, db: Session = Depends(get_db)) -> BulkEditOut:
    """Apply one action to many applications in a single transaction.

    Any unknown application or tag id rejects the whole request, so a stale
    selection can never be half-applied.
    """
    ids = list(dict.fromkeys(payload.ids))
    apps = list(
        db.execute(
            select(Application)
            .where(Application.id.in_(ids))
            .options(selectinload(Application.tags))
        ).scalars()
    )
    if len(apps) != len(ids):
        found = {a.id for a in apps}
        missing = [i for i in ids if i not in found]
        raise HTTPException(
            status_code=404, detail=f"Application not found: {missing[:10]}"
        )

    tags: list[Tag] = []
    if payload.action in ("add_tags", "remove_tags"):
        tag_ids = set(payload.tag_ids)
        tags = list(db.execute(select(Tag).where(Tag.id.in_(tag_ids))).scalars())
        if len(tags) != len(tag_ids):
            raise HTTPException(status_code=404, detail="Tag not found")

    if payload.action == "set_status":
        assert payload.status is not None  # guaranteed by BulkEditIn
        for app in apps:
            if app.status == payload.status:
                continue
            db.add(
                StatusEvent(
                    application_id=app.id,
                    from_status=app.status,
                    to_status=payload.status,
                    note="Status updated (bulk)",
                    source=EventSource.manual,
                )
            )
            app.status = payload.status
        message = f"Updated {len(apps)} application(s)."
    elif payload.action == "add_tags":
        for app in apps:
            for tag in tags:
                if tag not in app.tags:
                    app.tags.append(tag)
        message = f"Tagged {len(apps)} application(s)."
    elif payload.action == "remove_tags":
        drop = {t.id for t in tags}
        for app in apps:
            app.tags = [t for t in app.tags if t.id not in drop]
        message = f"Updated tags on {len(apps)} application(s)."
    else:
        for app in apps:
            _forget_dismissals(db, app.id)
            db.delete(app)
        message = f"Deleted {len(apps)} application(s)."

    db.commit()
    return BulkEditOut(affected=len(apps), message=message)


@router.get("/{app_id}", response_model=ApplicationDetailOut)
def get_application(
    app_id: int, db: Session = Depends(get_db)
) -> ApplicationDetailOut:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return _detail_out(db, app)


@router.patch("/{app_id}", response_model=ApplicationDetailOut)
def update_application(
    app_id: int, payload: ApplicationUpdate, db: Session = Depends(get_db)
) -> ApplicationDetailOut:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")

    data = payload.model_dump(exclude_unset=True)
    status_note = data.pop("status_note", None)
    new_status = data.get("status")

    if new_status is not None and new_status != app.status:
        db.add(
            StatusEvent(
                application_id=app.id,
                from_status=app.status,
                to_status=new_status,
                note=status_note or "Status updated",
                source=EventSource.manual,
            )
        )

    for key, value in data.items():
        setattr(app, key, value)

    db.commit()
    db.refresh(app)
    return _detail_out(db, app)


@router.delete("/{app_id}", response_model=MessageOut)
def delete_application(app_id: int, db: Session = Depends(get_db)) -> MessageOut:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    _forget_dismissals(db, app.id)
    db.execute(delete(ApplicationContact).where(ApplicationContact.application_id == app.id))
    db.delete(app)
    db.commit()
    return MessageOut(message="Application deleted")
