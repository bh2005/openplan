from test_api import c  # noqa: F401,E402  (setzt DATA_DIR/ADMIN_PASSWORD vor allen App-Importen)


def _wizard(c, kind="patchpanel", name="Patchfelder RZ/E1"):
    body = {"kind": kind, "name": name, "description": "", "start_date": "2026-11-23"}
    r = c.post("/api/projects/wizard", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_patchpanel_template_structure_de_en(c):
    c.put("/api/auth/profile", json={"lang": "de"})
    d = _wizard(c)
    names = {t["name"]: t for t in d["tasks"]}
    assert len(d["tasks"]) >= 35 and d["project"]["finish"]
    assert "Patchaufträge (aus Strippenwerk)" in names and names["Patchaufträge (aus Strippenwerk)"]["summary"]
    assert any("Standort 1" in n for n in names) and any("Standort 2" in n for n in names)
    assert any(t["milestone"] for t in d["tasks"]) and sum(1 for t in d["tasks"] if t["milestone"]) >= 4      # Gates und Standort-Meilensteine
    # der Abschnitt für Strippenwerk hat ein Platzhalter-Kind, an das weitere Vorgänge angehängt werden können
    parent = names["Patchaufträge (aus Strippenwerk)"]
    assert any(t["parent_id"] == parent["id"] for t in d["tasks"])
    c.put("/api/auth/profile", json={"lang": "en"})
    e = _wizard(c, name="Patch panels EN")
    assert any(t["name"] == "Patch orders (from Strippenwerk)" for t in e["tasks"]) and any("Fibre loss test" in t["name"] for t in e["tasks"])
    c.put("/api/auth/profile", json={"lang": "de"})
    assert c.post("/api/projects/wizard", json={"kind": "gibtsnicht", "name": "x", "start_date": "2026-11-23"}).status_code == 422


def test_template_accepts_strippenwerk_refs_and_events(c):
    pid = _wizard(c, name="Refs")["project"]["id"]
    tasks = c.get("/api/projects/%d" % pid).json()["tasks"]
    summary = [t for t in tasks if t["name"] == "Patchaufträge (aus Strippenwerk)"][0]
    # Strippenwerk legt je Patchauftrag einen Vorgang unter dem Abschnitt an
    r = c.post("/api/projects/%d/tasks" % pid, json={"name": "PA-0001 Trunk RZ ↔ Etage 1", "parent_id": summary["id"], "duration": 3})
    assert r.status_code == 201, r.text
    tid = [t for t in c.get("/api/projects/%d" % pid).json()["tasks"] if t["name"].startswith("PA-0001")][0]["id"]
    ev = c.post("/api/tasks/%d/events" % tid, json={"percent": 40, "note": "12 von 24 erledigt", "system": "strippenwerk",
                                                    "ref": "PA-0001", "url": "https://opp.example.test/workorders/1"})
    assert ev.status_code == 200 and ev.json()["changed"] and ev.json()["task"]["status"] == "in_progress" and ev.json()["task"]["percent"] == 40      # Fortschritt > 0 = in Arbeit
    again = c.post("/api/tasks/%d/events" % tid, json={"percent": 40, "note": "12 von 24 erledigt", "system": "strippenwerk",
                                                       "ref": "PA-0001", "url": "https://opp.example.test/workorders/1"})
    assert again.json()["changed"] is False                                                                       # idempotent
    look = c.get("/api/projects/%d/lookup?ref=PA-0001&system=strippenwerk" % pid).json()["items"]
    assert [i["id"] for i in look] == [tid] and look[0]["refs"]["strippenwerk"]["url"].endswith("/workorders/1")
    done = c.post("/api/tasks/%d/events" % tid, json={"status": "done"})
    assert done.json()["task"]["percent"] == 100
