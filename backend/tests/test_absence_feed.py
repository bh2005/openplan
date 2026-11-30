from test_api import _login, c, mk  # noqa: F401,E402  (setzt DATA_DIR/ADMIN_PASSWORD vor allen App-Importen)

from fastapi.testclient import TestClient  # noqa: E402

from main import app  # noqa: E402


def _client(token):
    cl = TestClient(app)
    cl.headers["Authorization"] = "Bearer " + token
    return cl


def _token(c, absences, name):
    r = c.post("/api/admin/tokens", json={"name": name, "username": "svc-" + name, "role": "viewer", "scope": "read",
                                          "project_ids": [], "expires_days": 30, "absences": absences})
    assert r.status_code == 201, r.text
    return r.json()


def test_feed_needs_release_and_hides_private_data(c):
    # persönliche Abwesenheiten anlegen (als Admin): Urlaub + Krankheit mit Notiz
    assert c.post("/api/me/absences", json={"start_date": "2026-12-01", "end_date": "2026-12-05", "kind": "vacation", "note": "geheim"}).status_code == 201
    assert c.post("/api/me/absences", json={"start_date": "2026-12-10", "end_date": "2026-12-11", "kind": "sick", "note": "Arzt"}).status_code == 201
    assert c.post("/api/me/absences", json={"start_date": "2027-06-01", "end_date": "2027-06-02", "kind": "training"}).status_code == 201

    ohne = _token(c, False, "ohne")
    assert ohne["absences"] is False
    r = _client(ohne["token"]).get("/api/absences")
    assert r.status_code == 403 and "Abwesenheiten" in r.json()["detail"]
    assert c.get("/api/absences").status_code == 403                                  # angemeldeter Benutzer (Browser-Sitzung): ebenfalls nicht

    mit = _token(c, True, "mit")
    assert next(t for t in c.get("/api/admin/tokens").json() if t["id"] == mit["id"])["absences"] is True
    cl = _client(mit["token"])
    d = cl.get("/api/absences?start=2026-11-25&end=2027-01-31").json()
    assert [(a["start_date"], a["kind"]) for a in d["absences"]] == [("2026-12-01", "vacation"), ("2026-12-10", "other")]   # Krankheit -> other, Training liegt außerhalb
    assert all(a["username"] == "admin" for a in d["absences"]) and "geheim" not in str(d) and "Arzt" not in str(d)
    assert {"id", "username", "email", "start_date", "end_date", "kind"} <= set(d["absences"][0])
    # Überschneidung am Rand zählt
    assert len(cl.get("/api/absences?start=2026-12-05&end=2026-12-10").json()["absences"]) == 2
    assert cl.get("/api/absences?start=2026-12-06&end=2026-12-09").json()["absences"] == []
    assert cl.get("/api/absences?start=2027-01-02&end=2026-01-01").status_code == 422
    assert cl.get("/api/absences?start=2026-01-01&end=2030-01-01").status_code == 422
    assert cl.get("/api/absences").status_code == 200                                  # Standard: ab heute, 1 Jahr
    assert "Freigabe Abwesenheiten" in str(c.get("/api/admin/audit?action=token.create").json())
    for a in c.get("/api/me/absences").json():                                         # gemeinsame Test-DB: nichts zurücklassen
        assert c.delete("/api/me/absences/%d" % a["id"]).status_code == 200
