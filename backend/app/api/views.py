from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import SavedView
from ..schemas import (
    MessageOut,
    SavedViewConfig,
    SavedViewCreate,
    SavedViewOut,
    SavedViewUpdate,
)

router = APIRouter(prefix="/api/views", tags=["views"])


def _out(view: SavedView) -> SavedViewOut:
    return SavedViewOut(
        id=view.id,
        name=view.name,
        config=SavedViewConfig.model_validate_json(view.config),
        created_at=view.created_at,
    )


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(SavedView.id).where(func.lower(SavedView.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(SavedView.id != exclude_id)
    return db.execute(stmt).first() is not None


@router.get("", response_model=list[SavedViewOut])
def list_views(db: Session = Depends(get_db)) -> list[SavedViewOut]:
    views = db.execute(select(SavedView).order_by(func.lower(SavedView.name))).scalars()
    return [_out(v) for v in views]


@router.post("", response_model=SavedViewOut, status_code=201)
def create_view(payload: SavedViewCreate, db: Session = Depends(get_db)) -> SavedViewOut:
    if _name_taken(db, payload.name):
        raise HTTPException(status_code=409, detail="A view with that name already exists")
    view = SavedView(name=payload.name, config=payload.config.model_dump_json())
    db.add(view)
    db.commit()
    db.refresh(view)
    return _out(view)


@router.patch("/{view_id}", response_model=SavedViewOut)
def update_view(
    view_id: int, payload: SavedViewUpdate, db: Session = Depends(get_db)
) -> SavedViewOut:
    view = db.get(SavedView, view_id)
    if view is None:
        raise HTTPException(status_code=404, detail="View not found")
    if payload.name is not None:
        if _name_taken(db, payload.name, exclude_id=view.id):
            raise HTTPException(
                status_code=409, detail="A view with that name already exists"
            )
        view.name = payload.name
    if payload.config is not None:
        view.config = payload.config.model_dump_json()
    db.commit()
    db.refresh(view)
    return _out(view)


@router.delete("/{view_id}", response_model=MessageOut)
def delete_view(view_id: int, db: Session = Depends(get_db)) -> MessageOut:
    view = db.get(SavedView, view_id)
    if view is None:
        raise HTTPException(status_code=404, detail="View not found")
    db.delete(view)
    db.commit()
    return MessageOut(message="View deleted")
