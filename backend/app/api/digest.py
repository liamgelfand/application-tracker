from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..db import get_db
from ..schemas import DigestOut
from ..services.follow_ups import build_digest

router = APIRouter(prefix="/api/digest", tags=["digest"])


@router.get("", response_model=DigestOut)
def get_digest(db: Session = Depends(get_db)) -> DigestOut:
    """What happened in the last seven days, plus what needs attention now."""
    return build_digest(db)
