"""Offer CRUD, validation and first-year total."""

from __future__ import annotations


def _app(client, company="Acme", title="SWE"):
    r = client.post(
        "/api/applications", json={"company": company, "title": title, "status": "offer"}
    )
    assert r.status_code == 201
    return r.json()


def _offer(client, app_id, **extra):
    r = client.post(f"/api/applications/{app_id}/offers", json=extra)
    assert r.status_code == 201, r.text
    return r.json()


def test_offer_crud_and_total(client):
    app = _app(client)
    offer = _offer(
        client,
        app["id"],
        base_salary=150000,
        bonus=15000,
        equity=80000,
        equity_vest_years=4,
        sign_on=10000,
        pto_days=25,
        work_mode="hybrid",
        deadline="2026-12-20",
        benefits_notes="  401k match  ",
    )
    assert offer["first_year_total"] == 150000 + 15000 + 20000 + 10000
    assert offer["benefits_notes"] == "401k match"
    assert offer["status"] == "pending"

    r = client.patch(f"/api/offers/{offer['id']}", json={"status": "negotiating", "bonus": 20000})
    assert r.status_code == 200
    assert r.json()["first_year_total"] == 150000 + 20000 + 20000 + 10000

    assert client.get(f"/api/applications/{app['id']}/offers").json()[0]["id"] == offer["id"]
    assert client.get("/api/offers").json()[0]["company"] == "Acme"

    assert client.delete(f"/api/offers/{offer['id']}").status_code == 200
    assert client.get(f"/api/offers/{offer['id']}").status_code == 404


def test_offer_validation(client):
    app = _app(client)
    url = f"/api/applications/{app['id']}/offers"
    assert client.post(url, json={"base_salary": -1}).status_code == 422
    assert client.post(url, json={"equity_vest_years": 0}).status_code == 422
    assert client.post(url, json={"status": "maybe"}).status_code == 422
    assert client.post(url, json={"work_mode": "moon"}).status_code == 422
    assert client.post(url, json={"deadline": "soon"}).status_code == 422
    assert client.post("/api/applications/999/offers", json={}).status_code == 404


def test_offer_patch_rejects_null_for_required_fields(client):
    offer = _offer(client, _app(client)["id"], base_salary=100)
    for field in ("base_salary", "bonus", "equity", "equity_vest_years", "sign_on", "status"):
        r = client.patch(f"/api/offers/{offer['id']}", json={field: None})
        assert r.status_code == 422, field
    # Optional fields can be cleared.
    client.patch(f"/api/offers/{offer['id']}", json={"deadline": "2026-12-20"})
    r = client.patch(f"/api/offers/{offer['id']}", json={"deadline": None})
    assert r.status_code == 200 and r.json()["deadline"] is None
    assert client.patch("/api/offers/999", json={}).status_code == 404


def test_offers_follow_application_delete_and_merge(client):
    a = _app(client, "A")
    b = _app(client, "B")
    _offer(client, a["id"])
    _offer(client, b["id"])
    r = client.post("/api/applications/merge", json={"source_id": b["id"], "target_id": a["id"]})
    assert r.status_code == 200, r.text
    assert len(client.get(f"/api/applications/{a['id']}/offers").json()) == 2
    client.delete(f"/api/applications/{a['id']}")
    assert client.get("/api/offers").json() == []
