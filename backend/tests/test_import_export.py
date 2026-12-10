def test_csv_import_and_export(client):
    csv_data = "company,title,status\nAcme,SWE,applied\nGlobex,PM,interview\n"
    r = client.post(
        "/api/applications/import",
        files={"file": ("apps.csv", csv_data, "text/csv")},
    )
    assert r.status_code == 200
    assert "2" in r.json()["message"]
    assert len(client.get("/api/applications").json()) == 2

    csv_out = client.get("/api/applications/export?format=csv")
    assert csv_out.status_code == 200
    assert "Acme" in csv_out.text
    assert "Globex" in csv_out.text

    json_out = client.get("/api/applications/export?format=json")
    assert json_out.status_code == 200
    assert len(json_out.json()) == 2


def test_json_import(client):
    payload = [{"company": "Initech", "title": "Engineer", "status": "offer"}]
    import json

    r = client.post(
        "/api/applications/import",
        files={"file": ("apps.json", json.dumps(payload), "application/json")},
    )
    assert r.status_code == 200
    apps = client.get("/api/applications").json()
    assert len(apps) == 1
    assert apps[0]["status"] == "offer"


def test_import_skips_empty_rows(client):
    csv_data = "company,title,status\n,,\nReal,Dev,saved\n"
    r = client.post(
        "/api/applications/import",
        files={"file": ("apps.csv", csv_data, "text/csv")},
    )
    assert r.status_code == 200
    assert len(client.get("/api/applications").json()) == 1


def _import(client, name, content, ctype="text/csv"):
    return client.post(
        "/api/applications/import", files={"file": (name, content, ctype)}
    )


def test_job_id_round_trips_through_export_and_import(client):
    client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE", "job_id": "REQ-42"},
    )
    exported = client.get("/api/applications/export?format=json").json()
    assert exported[0]["job_id"] == "REQ-42"
    assert "job_id" in client.get("/api/applications/export?format=csv").text

    csv_data = "company,title,job_id\nGlobex,PM,G-7\n"
    assert _import(client, "apps.csv", csv_data).status_code == 200
    globex = [a for a in client.get("/api/applications").json() if a["company"] == "Globex"]
    assert globex[0]["job_id"] == "G-7"


def test_import_skips_exact_duplicates_and_reports_them(client):
    client.post(
        "/api/applications",
        json={"company": "Acme", "title": "SWE", "job_id": "R1"},
    )
    csv_data = (
        "company,title,job_id,status\n"
        "Acme,SWE,R1,applied\n"  # duplicates the existing row
        "Acme,SWE,R2,applied\n"  # different requisition: keep
    )
    r = _import(client, "apps.csv", csv_data)
    assert r.status_code == 200
    message = r.json()["message"]
    assert "Imported 1" in message
    assert "Skipped 1 duplicate" in message
    assert len(client.get("/api/applications").json()) == 2


def test_import_keeps_repeated_rows_within_one_file(client):
    csv_data = (
        "company,title,location\n"
        "Google,Software Engineer,NYC\n"
        "Google,Software Engineer,Seattle\n"
    )
    r = _import(client, "apps.csv", csv_data)
    assert "Imported 2" in r.json()["message"]
    assert "Skipped" not in r.json()["message"]
    locations = sorted(a["location"] for a in client.get("/api/applications").json())
    assert locations == ["NYC", "Seattle"]


def test_reimporting_an_export_adds_nothing(client):
    client.post(
        "/api/applications",
        json={
            "company": "Acme",
            "title": "SWE",
            "date_applied": "2026-01-02T03:04:05",
        },
    )
    exported = client.get("/api/applications/export?format=csv").text
    r = _import(client, "apps.csv", exported)
    assert "Imported 0" in r.json()["message"]
    assert len(client.get("/api/applications").json()) == 1


def test_import_reports_unknown_statuses(client):
    csv_data = "company,title,status\nAcme,SWE,wishlist\nGlobex,PM,offer\nInitech,Dev,\n"
    r = _import(client, "apps.csv", csv_data)
    assert r.status_code == 200
    assert "1 row(s) had an unrecognized status" in r.json()["message"]
    statuses = {a["company"]: a["status"] for a in client.get("/api/applications").json()}
    assert statuses == {"Acme": "saved", "Globex": "offer", "Initech": "saved"}


def test_import_rejects_oversized_file(client):
    from app.api.applications import _MAX_IMPORT_BYTES

    big = "company,title\n" + "x" * _MAX_IMPORT_BYTES
    r = _import(client, "apps.csv", big)
    assert r.status_code == 413
    assert client.get("/api/applications").json() == []
