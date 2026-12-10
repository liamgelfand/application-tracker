def _app(client, company="Acme", **kw):
    r = client.post(
        "/api/applications",
        json={"company": company, "title": "SWE", "status": "applied", **kw},
    )
    assert r.status_code == 201
    return r.json()


def _tag(client, name, color=None):
    r = client.post("/api/tags", json={"name": name, "color": color})
    assert r.status_code == 201, r.text
    return r.json()


def test_tag_crud_and_uniqueness(client):
    t = _tag(client, "  Dream   job ", "#AABBCC")
    assert t["name"] == "Dream job"
    assert t["color"] == "#aabbcc"

    assert client.post("/api/tags", json={"name": "dream JOB"}).status_code == 409
    assert client.post("/api/tags", json={"name": "   "}).status_code == 422
    assert client.post("/api/tags", json={"name": "x", "color": "red"}).status_code == 422

    other = _tag(client, "Remote")
    r = client.patch(f"/api/tags/{other['id']}", json={"name": "dream job"})
    assert r.status_code == 409
    r = client.patch(f"/api/tags/{other['id']}", json={"name": "Hybrid"})
    assert r.json()["name"] == "Hybrid"

    # Null guard: a name cannot be cleared, a color can.
    assert client.patch(f"/api/tags/{t['id']}", json={"name": None}).status_code == 422
    r = client.patch(f"/api/tags/{t['id']}", json={"color": None})
    assert r.json()["color"] is None and r.json()["name"] == "Dream job"

    assert client.patch("/api/tags/9999", json={"name": "z"}).status_code == 404
    assert client.delete(f"/api/tags/{other['id']}").status_code == 200
    assert [x["name"] for x in client.get("/api/tags").json()] == ["Dream job"]
    assert client.delete("/api/tags/9999").status_code == 404


def test_set_application_tags_and_filter(client):
    a = _app(client, "Acme")
    b = _app(client, "Beta")
    t1, t2 = _tag(client, "one"), _tag(client, "two")

    r = client.put(
        f"/api/applications/{a['id']}/tags", json={"tag_ids": [t1["id"], t2["id"]]}
    )
    assert r.status_code == 200 and len(r.json()) == 2
    client.put(f"/api/applications/{b['id']}/tags", json={"tag_ids": [t1["id"]]})

    detail = client.get(f"/api/applications/{a['id']}").json()
    assert {t["name"] for t in detail["tags"]} == {"one", "two"}

    listed = client.get("/api/applications", params={"tag_id": t1["id"]}).json()
    assert {x["company"] for x in listed} == {"Acme", "Beta"}
    assert all("tags" in x for x in listed)
    # Multiple tags are ANDed.
    both = [("tag_id", t1["id"]), ("tag_id", t2["id"])]
    listed = client.get("/api/applications", params=both).json()
    assert [x["company"] for x in listed] == ["Acme"]

    counts = {t["name"]: t["application_count"] for t in client.get("/api/tags").json()}
    assert counts == {"one": 2, "two": 1}

    bad = client.put(f"/api/applications/{a['id']}/tags", json={"tag_ids": [999]})
    assert bad.status_code == 404
    assert client.put("/api/applications/999/tags", json={"tag_ids": []}).status_code == 404

    # Deleting a tag detaches it; deleting an app leaves the tag.
    client.delete(f"/api/tags/{t2['id']}")
    tags = client.get(f"/api/applications/{a['id']}").json()["tags"]
    assert [t["name"] for t in tags] == ["one"]
    client.delete(f"/api/applications/{b['id']}")
    assert len(client.get("/api/tags").json()) == 1


def test_merge_unions_tags(client):
    a, b = _app(client, "Acme"), _app(client, "Acme")
    t1, t2 = _tag(client, "one"), _tag(client, "two")
    client.put(f"/api/applications/{a['id']}/tags", json={"tag_ids": [t1["id"], t2["id"]]})
    client.put(f"/api/applications/{b['id']}/tags", json={"tag_ids": [t1["id"]]})
    r = client.post(
        "/api/applications/merge", json={"source_id": a["id"], "target_id": b["id"]}
    )
    assert r.status_code == 200
    assert {t["name"] for t in r.json()["tags"]} == {"one", "two"}


def test_search_escapes_like_wildcards(client):
    _app(client, "100% Corp")
    _app(client, "Acme_Co")
    _app(client, "AcmeXCo")

    def names(q):
        found = client.get("/api/applications", params={"search": q}).json()
        return {x["company"] for x in found}

    assert names("%") == {"100% Corp"}
    assert names("Acme_") == {"Acme_Co"}
    assert names("acme") == {"Acme_Co", "AcmeXCo"}


def test_patch_null_required_fields_rejected(client):
    a = _app(client, "Acme")
    r = client.patch(
        f"/api/applications/{a['id']}",
        json={"company": None, "status": None, "notes": "n"},
    )
    assert r.status_code == 422
    got = client.get(f"/api/applications/{a['id']}").json()
    assert got["company"] == "Acme" and got["status"] == "applied"
