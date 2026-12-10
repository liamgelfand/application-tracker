CFG = {
    "status": "applied",
    "search": "acme",
    "tag_ids": [1],
    "sort": "company",
    "direction": "asc",
}


def test_view_crud(client):
    r = client.post("/api/views", json={"name": " Active  apps ", "config": CFG})
    assert r.status_code == 201
    view = r.json()
    assert view["name"] == "Active apps"
    assert view["config"] == CFG

    # Defaults fill in.
    r = client.post("/api/views", json={"name": "All", "config": {}})
    assert r.json()["config"]["sort"] == "updated"
    assert r.json()["config"]["direction"] == "desc"

    dup = client.post("/api/views", json={"name": "active APPS", "config": {}})
    assert dup.status_code == 409
    assert [v["name"] for v in client.get("/api/views").json()] == ["Active apps", "All"]

    r = client.patch(f"/api/views/{view['id']}", json={"name": "Renamed"})
    assert r.json()["name"] == "Renamed" and r.json()["config"] == CFG
    clash = client.patch(f"/api/views/{view['id']}", json={"name": "all"})
    assert clash.status_code == 409
    # Renaming to its own name (different case) is fine.
    same = client.patch(f"/api/views/{view['id']}", json={"name": "renamed"})
    assert same.status_code == 200

    r = client.patch(f"/api/views/{view['id']}", json={"config": {"status": "offer"}})
    assert r.json()["config"]["status"] == "offer"

    assert client.delete(f"/api/views/{view['id']}").status_code == 200
    assert client.delete(f"/api/views/{view['id']}").status_code == 404
    assert client.patch("/api/views/999", json={"name": "x"}).status_code == 404


def test_view_validation(client):
    bad = [
        {"name": "", "config": {}},
        {"name": "x" * 81, "config": {}},
        {"name": "v", "config": {"status": "nope"}},
        {"name": "v", "config": {"sort": "drop table"}},
        {"name": "v", "config": {"surprise": 1}},
        {"name": "v", "config": {"search": "x" * 201}},
    ]
    for body in bad:
        assert client.post("/api/views", json=body).status_code == 422, body


def test_view_patch_nulls_rejected(client):
    v = client.post("/api/views", json={"name": "v", "config": {}}).json()
    assert client.patch(f"/api/views/{v['id']}", json={"name": None}).status_code == 422
    assert client.patch(f"/api/views/{v['id']}", json={"config": None}).status_code == 422
