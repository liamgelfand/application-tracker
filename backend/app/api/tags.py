from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Application, Tag, application_tags
from ..schemas import (
    ApplicationTagsIn,
    MessageOut,
    TagCreate,
    TagOut,
    TagUpdate,
    TagWithCountOut,
)

router = APIRouter(tags=["tags"])


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(Tag.id).where(func.lower(Tag.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(Tag.id != exclude_id)
    return db.execute(stmt).first() is not None


@router.get("/api/tags", response_model=list[TagWithCountOut])
def list_tags(db: Session = Depends(get_db)) -> list[TagWithCountOut]:
    rows = db.execute(
        select(Tag, func.count(application_tags.c.application_id))
        .outerjoin(application_tags, application_tags.c.tag_id == Tag.id)
        .group_by(Tag.id)
        .order_by(func.lower(Tag.name))
    ).all()
    return [
        TagWithCountOut(id=t.id, name=t.name, color=t.color, application_count=n)
        for t, n in rows
    ]


@router.post("/api/tags", response_model=TagOut, status_code=201)
def create_tag(payload: TagCreate, db: Session = Depends(get_db)) -> Tag:
    if _name_taken(db, payload.name):
        raise HTTPException(status_code=409, detail="A tag with that name already exists")
    tag = Tag(name=payload.name, color=payload.color)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return tag


@router.patch("/api/tags/{tag_id}", response_model=TagOut)
def update_tag(tag_id: int, payload: TagUpdate, db: Session = Depends(get_db)) -> Tag:
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    data = payload.model_dump(exclude_unset=True)
    if "name" in data:
        if _name_taken(db, data["name"], exclude_id=tag.id):
            raise HTTPException(
                status_code=409, detail="A tag with that name already exists"
            )
        tag.name = data["name"]
    if "color" in data:  # null is meaningful here: clears the color
        tag.color = data["color"]
    db.commit()
    db.refresh(tag)
    return tag


@router.delete("/api/tags/{tag_id}", response_model=MessageOut)
def delete_tag(tag_id: int, db: Session = Depends(get_db)) -> MessageOut:
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status_code=404, detail="Tag not found")
    db.delete(tag)  # association rows are removed with it
    db.commit()
    return MessageOut(message="Tag deleted")


@router.put("/api/applications/{app_id}/tags", response_model=list[TagOut])
def set_application_tags(
    app_id: int, payload: ApplicationTagsIn, db: Session = Depends(get_db)
) -> list[Tag]:
    """Replace the full tag set of one application."""
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    ids = set(payload.tag_ids)
    tags = list(db.execute(select(Tag).where(Tag.id.in_(ids))).scalars().all()) if ids else []
    if len(tags) != len(ids):
        raise HTTPException(status_code=404, detail="Tag not found")
    app.tags = tags
    db.commit()
    db.refresh(app)
    return app.tags
