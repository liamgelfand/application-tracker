from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..db import get_db
from ..models import Application, Offer
from ..schemas import (
    MessageOut,
    OfferCreate,
    OfferListItemOut,
    OfferOut,
    OfferUpdate,
)

router = APIRouter(prefix="/api/offers", tags=["offers"])
# Offers as seen from an application; mounted under /api/applications.
application_router = APIRouter(prefix="/api/applications", tags=["offers"])


def _get_offer(db: Session, offer_id: int) -> Offer:
    offer = db.get(Offer, offer_id)
    if offer is None:
        raise HTTPException(status_code=404, detail="Offer not found")
    return offer


def _get_application(db: Session, app_id: int) -> Application:
    app = db.get(Application, app_id)
    if app is None:
        raise HTTPException(status_code=404, detail="Application not found")
    return app


def _list_out(offer: Offer) -> OfferListItemOut:
    return OfferListItemOut(
        **OfferOut.model_validate(offer).model_dump(),
        company=offer.application.company,
        title=offer.application.title,
    )


@router.get("", response_model=list[OfferListItemOut])
def list_offers(db: Session = Depends(get_db)) -> list[OfferListItemOut]:
    rows = db.execute(
        select(Offer).options(joinedload(Offer.application)).order_by(Offer.id)
    ).scalars()
    return [_list_out(o) for o in rows]


@router.get("/{offer_id}", response_model=OfferOut)
def get_offer(offer_id: int, db: Session = Depends(get_db)) -> Offer:
    return _get_offer(db, offer_id)


@router.patch("/{offer_id}", response_model=OfferOut)
def update_offer(
    offer_id: int, payload: OfferUpdate, db: Session = Depends(get_db)
) -> Offer:
    offer = _get_offer(db, offer_id)
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(offer, key, value)
    db.commit()
    db.refresh(offer)
    return offer


@router.delete("/{offer_id}", response_model=MessageOut)
def delete_offer(offer_id: int, db: Session = Depends(get_db)) -> MessageOut:
    db.delete(_get_offer(db, offer_id))
    db.commit()
    return MessageOut(message="Offer deleted")


# ---------- Per application ----------
@application_router.get("/{app_id}/offers", response_model=list[OfferOut])
def list_application_offers(app_id: int, db: Session = Depends(get_db)) -> list[Offer]:
    return list(_get_application(db, app_id).offers)


@application_router.post("/{app_id}/offers", response_model=OfferOut, status_code=201)
def create_offer(
    app_id: int, payload: OfferCreate, db: Session = Depends(get_db)
) -> Offer:
    app = _get_application(db, app_id)
    offer = Offer(application_id=app.id, **payload.model_dump())
    db.add(offer)
    db.commit()
    db.refresh(offer)
    return offer
