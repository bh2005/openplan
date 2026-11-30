from test_api import _login, c  # noqa: F401,E402  (setzt DATA_DIR/ADMIN_PASSWORD vor allen App-Importen)

from fastapi.testclient import TestClient  # noqa: E402

import sessions  # noqa: E402
from main import app  # noqa: E402

UA_WIN = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0"
UA_PHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"


def _device(ua, user="admin", pw="testpass123"):
    cl = TestClient(app)
    r = cl.post("/api/auth/login", json={"username": user, "password": pw}, headers={"User-Agent": ua})
    assert r.status_code == 200, r.text
    cl.headers["Authorization"] = "Bearer " + r.json()["token"]
    cl.headers["User-Agent"] = ua
    return cl


def test_device_label():
    assert sessions.device(UA_WIN) == "Edge auf Windows" and sessions.device(UA_PHONE) == "Safari auf iOS" and sessions.device("") == "Unbekannt"


def test_list_end_one_and_logout_others(c):
    c.post("/api/users", json={"username": "sess_multi", "password": "sessmulti-pw-1", "role": "viewer"})     # eigener Benutzer: die Sitzung von `c` bleibt unberührt
    a, b, d = (_device(ua, "sess_multi", "sessmulti-pw-1") for ua in (UA_WIN, UA_PHONE, UA_WIN))
    lst = a.get("/api/auth/sessions").json()["sessions"]
    assert len(lst) >= 3 and sum(s["current"] for s in lst) == 1
    cur = next(s for s in lst if s["current"])
    assert cur["device"] == "Edge auf Windows" and cur["created_at"] and cur["last_seen"]
    assert any(s["device"] == "Safari auf iOS" and not s["current"] for s in lst)
    # fremde Sitzung beenden → dort 401, hier weiter ok
    other = next(s for s in b.get("/api/auth/sessions").json()["sessions"] if s["current"])
    assert a.delete("/api/auth/sessions/" + other["id"]).status_code == 200
    assert b.get("/api/auth/me").status_code == 401 and a.get("/api/auth/me").status_code == 200
    assert a.delete("/api/auth/sessions/" + other["id"]).status_code == 404                 # gibt es nicht mehr
    # alle anderen beenden
    r = a.post("/api/auth/sessions/logout-others")
    assert r.status_code == 200 and r.json()["ended"] >= 1 and [s["current"] for s in r.json()["sessions"]] == [True]
    assert d.get("/api/auth/me").status_code == 401 and a.get("/api/auth/me").status_code == 200
    # sich selbst abmelden
    me = a.get("/api/auth/sessions").json()["sessions"][0]["id"]
    assert a.delete("/api/auth/sessions/" + me).status_code == 200 and a.get("/api/auth/me").status_code == 401
    log = str(c.get("/api/admin/audit?action=sessions").json())
    assert "sessions.logout_others" in log and "sessions.end" in log


def test_sessions_are_private_and_admin_logout_clears(c):
    c.post("/api/users", json={"username": "sess_user", "password": "sessuser-pw-1", "role": "viewer"})
    u = _device(UA_PHONE, "sess_user", "sessuser-pw-1")
    adm = _device(UA_WIN)
    mine = u.get("/api/auth/sessions").json()["sessions"]
    assert len(mine) == 1 and mine[0]["current"]
    assert adm.delete("/api/auth/sessions/" + mine[0]["id"]).status_code == 404            # fremde Kennung: nicht auffindbar
    assert u.get("/api/auth/me").status_code == 200
    uid = next(x["id"] for x in c.get("/api/users").json() if x["username"] == "sess_user")
    assert c.post("/api/users/%d/logout" % uid).status_code == 200
    assert u.get("/api/auth/me").status_code == 401
    fresh = _device(UA_PHONE, "sess_user", "sessuser-pw-1")                                 # neue Anmeldung geht, Liste hat nur sie
    assert len(fresh.get("/api/auth/sessions").json()["sessions"]) == 1
    # Passwortwechsel: alte Sitzungen weg, aktuelle bekommt ein neues Token und bleibt in der Liste
    other = _device(UA_WIN, "sess_user", "sessuser-pw-1")
    r = fresh.post("/api/auth/password", json={"old_password": "sessuser-pw-1", "new_password": "sessuser-pw-2"})
    assert r.status_code == 200
    fresh.headers["Authorization"] = "Bearer " + r.json()["token"]
    assert other.get("/api/auth/me").status_code == 401 and fresh.get("/api/auth/me").status_code == 200
    assert len(fresh.get("/api/auth/sessions").json()["sessions"]) == 1
    assert TestClient(app).get("/api/auth/sessions").status_code == 401


def test_old_tokens_without_sid_still_work(c):
    import auth
    tok = auth.create_token(1, "admin", "admin", 0)                                       # wie vor 0.17.0 ausgestellt
    cl = TestClient(app)
    cl.headers["Authorization"] = "Bearer " + tok
    r = cl.get("/api/auth/sessions")
    assert r.status_code == 200 and not any(s["current"] for s in r.json()["sessions"])
