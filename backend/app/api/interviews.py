from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..db import get_db
from ..models import Application, Interview, Suggestion, SuggestionKind, SuggestionStatus
from ..schemas import (
    InterviewConfirmIn,
    InterviewCreate,
    InterviewListItemOut,
    InterviewOut,
    InterviewUpdate,
    MessageOut,
)
from ..services.ics import build_calendar

router = APIRouter(prefix="/api/interviews", tags=["interviews"])
# Interviews as seen from an application; mounted under /api/applications.
application_router = APIRouter(prefix="/api/applications", tags=["interviews"])
# Confirming a proposed time; mounted under /api/suggestions.
suggestion_router = APIRouter(prefix="/api/suggestions", tags=["interviews"])

# Longest allowed interview (InterviewBase.duration_minutes), so one query bound
# is enough to find everything that has not finished yet.
_MAX_DURATION = timedelta(minutes=1440)


def _get_interview(db: Session, interview_id: int) -> Interview:
    interview = db.get(Interview, interview_id)
    if interview is None:
        raise HTTPException(status_code=404, detail="Interview not found")
    return interview


def _get_application(db: Session, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


def _list_out(interview: Interview) -> InterviewListItemOut:
    return InterviewListItemOut(
        **InterviewOut.model_validate(interview).model_dump(),
        company=interview.application.company,
        title=interview.application.title,
    )


def _upcoming(db: Session) -> list[Interview]:
    """Interviews that haven't finished yet, soonest first."""
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(Interview)
        .options(joinedload(Interview.application))
        .where(Interview.scheduled_at >= now - _MAX_DURATION)
        .order_by(Interview.scheduled_at, Interview.id)
    ).scalars()
    return [
        i for i in rows if i.scheduled_at + timedelta(minutes=i.duration_minutes) >= now
    ]


def _ics_response(content: str, filename: str) -> Response:
    return Response(
        content=content,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------- Interviews ----------
@router.get("", response_model=list[InterviewListItemOut])
def list_interviews(
    upcoming: bool = Query(False, description="Only interviews that haven't finished"),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> list[InterviewListItemOut]:
    if upcoming:
        rows = _upcoming(db)[:limit]
    else:
        rows = list(
            db.execute(
                select(Interview)
                .options(joinedload(Interview.application))
                .order_by(Interview.scheduled_at.desc(), Interview.id.desc())
                .limit(limit)
            ).scalars()
        )
    return [_list_out(i) for i in rows]


# Declared before /{interview_id} so "calendar.ics" isn't parsed as an id.
@router.get("/calendar.ics")
def download_calendar(db: Session = Depends(get_db)) -> Response:
    """One calendar file with every upcoming interview, to import or subscribe to."""
    content = build_calendar(_upcoming(db), name="Interviews")
    return _ics_response(content, "interviews.ics")


@router.get("/{interview_id}", response_model=InterviewOut)
def get_interview(interview_id: int, db: Session = Depends(get_db)) -> Interview:
    return _get_interview(db, interview_id)


@router.patch("/{interview_id}", response_model=InterviewOut)
def update_interview(
    interview_id: int, payload: InterviewUpdate, db: Session = Depends(get_db)
) -> Interview:
    interview = _get_interview(db, interview_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(interview, key, value)
    db.commit()
    db.refresh(interview)
    return interview


@router.delete("/{interview_id}", response_model=MessageOut)
def delete_interview(interview_id: int, db: Session = Depends(get_db)) -> MessageOut:
    db.delete(_get_interview(db, interview_id))
    db.commit()
    return MessageOut(message="Interview deleted")


@router.get("/{interview_id}/ics")
def download_interview(interview_id: int, db: Session = Depends(get_db)) -> Response:
    interview = _get_interview(db, interview_id)
    content = build_calendar([interview], name=interview.application.company)
    return _ics_response(content, f"interview-{interview.id}.ics")


# ---------- Per application ----------
@application_router.get("/{app_id}/interviews", response_model=list[InterviewOut])
def list_application_interviews(
    app_id: int, db: Session = Depends(get_db)
) -> list[Interview]:
    app = _get_application(db, app_id)
    return list(app.interviews)


@application_router.post(
    "/{app_id}/interviews", response_model=InterviewOut, status_code=201
)
def create_interview(
    app_id: int, payload: InterviewCreate, db: Session = Depends(get_db)
) -> Interview:
    app = _get_application(db, app_id)
    interview = Interview(application_id=app.id, **payload.model_dump())
    db.add(interview)
    db.commit()
    db.refresh(interview)
    return interview


# ---------- From an email ----------
@suggestion_router.post("/{suggestion_id}/confirm-interview", response_model=InterviewOut)
def confirm_interview(
    suggestion_id: int, payload: InterviewConfirmIn, db: Session = Depends(get_db)
) -> Interview:
    """Create the interview the user picked from an email's proposed times.

    The only way an interview_time suggestion becomes an interview: approving it
    the usual way, or auto-apply, never creates one.
    """
    suggestion = db.get(Suggestion, suggestion_id)
    if suggestion is None:
        raise HTTPException(status_code=404, detail="Suggestion not found")
    if suggestion.kind != SuggestionKind.interview_time:
        raise HTTPException(status_code=400, detail="Not an interview suggestion")
    if suggestion.status != SuggestionStatus.pending:
        raise HTTPException(status_code=409, detail="Suggestion already resolved")

    app_id = payload.application_id or suggestion.application_id
    if app_id is None:
        raise HTTPException(status_code=422, detail="Choose the application this is for")
    app = _get_application(db, app_id)

    interview = Interview(
        application_id=app.id, **payload.model_dump(exclude={"application_id"})
    )
    db.add(interview)
    suggestion.application_id = app.id
    suggestion.status = SuggestionStatus.approved
    db.commit()
    db.refresh(interview)
    return interview
