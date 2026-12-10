def _apps(client, n):
    return [
        client.post(
            "/api/applications",
            json={"company": f"Co{i}", "title": "SWE", "status": "saved"},
        ).json()["id"]
        for i in range(n)
    ]


def _bulk(client, **body):
    return client.post("/api/applications/bulk", json=body)


def test_bulk_set_status_records_events(client):
    ids = _apps(client, 3)
    r = _bulk(client, ids=ids, action="set_status", status="applied")
    assert r.status_code == 200 and r.json()["affected"] == 3
    for i in ids:
        d = client.get(f"/api/applications/{i}").json()
        assert d["status"] == "applied"
        assert len(d["events"]) == 2
    # Same status again adds no event.
    _bulk(client, ids=ids, action="set_status", status="applied")
    assert len(client.get(f"/api/applications/{ids[0]}").json()["events"]) == 2


def test_bulk_tags_add_remove(client):
    ids = _apps(client, 2)
    t1 = client.post("/api/tags", json={"name": "a"}).json()["id"]
    t2 = client.post("/api/tags", json={"name": "b"}).json()["id"]
    assert _bulk(client, ids=ids, action="add_tags", tag_ids=[t1, t2]).status_code == 200
    # Adding again is idempotent.
    assert _bulk(client, ids=ids, action="add_tags", tag_ids=[t1]).status_code == 200
    assert len(client.get(f"/api/applications/{ids[0]}").json()["tags"]) == 2
    assert _bulk(client, ids=ids, action="remove_tags", tag_ids=[t1]).status_code == 200
    tags = client.get(f"/api/applications/{ids[1]}").json()["tags"]
    assert [t["id"] for t in tags] == [t2]


def test_bulk_delete(client):
    ids = _apps(client, 3)
    r = _bulk(client, ids=ids[:2], action="delete")
    assert r.json()["affected"] == 2
    assert len(client.get("/api/applications").json()) == 1


def test_bulk_is_atomic_on_unknown_id(client):
    ids = _apps(client, 2)
    r = _bulk(client, ids=[*ids, 9999], action="delete")
    assert r.status_code == 404
    assert len(client.get("/api/applications").json()) == 2
    r = _bulk(client, ids=ids, action="add_tags", tag_ids=[9999])
    assert r.status_code == 404


def test_bulk_validation(client):
    ids = _apps(client, 1)
    assert _bulk(client, ids=[], action="delete").status_code == 422
    assert _bulk(client, ids=list(range(1, 202)), action="delete").status_code == 422
    assert _bulk(client, ids=ids, action="set_status").status_code == 422
    assert _bulk(client, ids=ids, action="set_status", status="bogus").status_code == 422
    assert _bulk(client, ids=ids, action="add_tags").status_code == 422
    assert _bulk(client, ids=ids, action="explode").status_code == 422
    # Duplicate ids are tolerated.
    dup = _bulk(client, ids=[ids[0], ids[0]], action="set_status", status="offer")
    assert dup.json()["affected"] == 1
