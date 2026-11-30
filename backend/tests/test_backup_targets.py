"""Externe Sicherungsziele: Pfad (NAS/NFS/SMB eingehängt), S3, WebDAV; Verschlüsselung, Aufbewahrung, Fehlerverhalten."""
from test_api import _login, c  # noqa: F401,E402  (setzt DATA_DIR/ADMIN_PASSWORD vor allen App-Importen)

import hashlib  # noqa: E402
import io  # noqa: E402
import re  # noqa: E402
import tarfile  # noqa: E402

import httpx  # noqa: E402
import pytest  # noqa: E402

import backup  # noqa: E402
import backup_targets as bt  # noqa: E402
import database  # noqa: E402

B = "/api/admin/backup"


@pytest.fixture(autouse=True)
def clean(c, monkeypatch, tmp_path):
    monkeypatch.setattr(bt, "SYNC", True)
    monkeypatch.setattr(backup, "BACKUP_DIR", tmp_path / "lokal")
    db = database.connect()
    db.execute("DELETE FROM app_settings WHERE key=?", (bt.SETTING_KEY,))
    db.commit()
    db.close()
    yield
    db = database.connect()
    db.execute("DELETE FROM app_settings WHERE key=?", (bt.SETTING_KEY,))
    db.commit()
    db.close()


def add(c, **kw):
    r = c.post(B + "/targets", json=kw)
    assert r.status_code == 201, r.text
    return r.json()


def backup_now(c):
    r = c.post(B)
    assert r.status_code == 201, r.text
    return r.json()["created"]


def stored(tid):
    db = database.connect()
    try:
        return bt.get(db, tid)
    finally:
        db.close()


def is_targz(p):
    try:
        with tarfile.open(p, "r:gz") as t:
            return "openplan.db" in t.getnames()
    except (tarfile.TarError, OSError):
        return False


def test_sigv4_matches_aws_test_vector():
    """Beispiel „GET Object mit Range“ aus der AWS-Dokumentation zu Signature Version 4."""
    empty = hashlib.sha256(b"").hexdigest()
    auth = bt.sigv4("GET", "/test.txt", {}, {"host": "examplebucket.s3.amazonaws.com", "range": "bytes=0-9", "x-amz-content-sha256": empty,
                                             "x-amz-date": "20130524T000000Z"}, empty, "20130524T000000Z", "us-east-1",
                    "AKIAIOSFODNN7EXAMPLE", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY")
    assert auth == ("AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20130524/us-east-1/s3/aws4_request,"
                    " SignedHeaders=host;range;x-amz-content-sha256;x-amz-date,"
                    " Signature=f0e8bdb87c964420e857bd35b5d6ed310bd44f0170aba48dd91039c6036bdb41")


def test_encrypt_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(bt, "CHUNK", 1000)                                             # mehrere Blöcke
    src, enc, out = tmp_path / "a.bin", tmp_path / "a.enc", tmp_path / "a.out"
    data = bytes(range(256)) * 20 + b"ende"
    src.write_bytes(data)
    bt.encrypt_file(src, enc, "geheim")
    raw = enc.read_bytes()
    assert raw[:6] == b"OPENC1" and data[:50] not in raw
    bt.decrypt_file(enc, out, "geheim")
    assert out.read_bytes() == data
    with pytest.raises(bt.TargetError):
        bt.decrypt_file(enc, tmp_path / "x", "falsch")
    cut = tmp_path / "cut.enc"                                                          # abgeschnitten (letzter Block fehlt)
    first_len = int.from_bytes(raw[26:30], "big")
    cut.write_bytes(raw[:30 + first_len])
    with pytest.raises(bt.TargetError):
        bt.decrypt_file(cut, tmp_path / "y", "geheim")
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    bt.encrypt_file(empty, tmp_path / "e.enc", "p")
    bt.decrypt_file(tmp_path / "e.enc", tmp_path / "e.out", "p")
    assert (tmp_path / "e.out").read_bytes() == b""


def test_validation_and_secrets(c, tmp_path):
    bad = lambda **kw: c.post(B + "/targets", json=kw).status_code                       # noqa: E731
    assert bad(type="ftp", name="x") == 422
    assert bad(type="path", name="x", path="relativ") == 422
    assert bad(type="s3", name="x", bucket="b") == 422                                   # Zugangsdaten fehlen
    assert bad(type="s3", name="x", bucket="b", access_key="a", secret_key="s", endpoint="ftp://x") == 422
    assert bad(type="webdav", name="x", url="nope") == 422
    assert bad(type="path", name="x", path=str(tmp_path), encrypt=True) == 422            # Passphrase fehlt
    t = add(c, type="s3", name="Archiv", bucket="b", access_key="AK", secret_key="SK", endpoint="http://s3.example.test:9000")
    assert t["secret_key_set"] is True and "secret_key" not in t and t["region"] == "us-east-1"
    lst = c.get(B + "/targets").json()
    assert [x["name"] for x in lst["items"]] == ["Archiv"] and "secret_key" not in lst["items"][0] and set(lst["types"]) == {"path", "s3", "webdav"}
    assert bad(type="path", name="archiv", path=str(tmp_path)) == 409                     # Name doppelt (ohne Groß/Klein)
    up = c.put(B + "/targets/" + t["id"], json={"keep": 3})
    assert up.status_code == 200 and up.json()["keep"] == 3 and up.json()["secret_key_set"] is True    # Secret bleibt
    assert stored(t["id"])["secret_key"] == "SK"
    assert c.put(B + "/targets/" + t["id"], json={"type": "path", "path": "/x"}).status_code == 422   # Typ fix
    log = str(c.get("/api/admin/audit?action=backup.target").json())
    assert "Archiv" in log and "SK" not in log
    assert c.delete(B + "/targets/" + t["id"]).status_code == 200
    assert c.get(B + "/targets").json()["items"] == []


def test_needs_admin(c):
    from fastapi.testclient import TestClient
    from main import app
    anon = TestClient(app)
    assert anon.get(B + "/targets").status_code == 401


def test_path_target_manual_and_prune(c, tmp_path):
    dest = tmp_path / "nas"
    t = add(c, type="path", name="NAS", path=str(dest), keep=2)
    r_ = c.post(B + "/targets/%s/test" % t["id"])
    assert r_.status_code == 200, r_.text
    b = backup_now(c)                                                                    # manuell → sofort extern
    assert (dest / b["name"]).is_file() and is_targz(dest / b["name"])
    st = c.get(B + "/targets").json()["items"][0]
    assert st["last_ok"] is True and st["last_name"] == b["name"]
    items = c.get(B + "/targets/%s/items" % t["id"]).json()
    assert [i["name"] for i in items] == [b["name"]] and items[0]["encrypted"] is False
    for _ in range(3):                                                                   # Aufbewahrung 2: nur die neuesten bleiben
        a = backup.create("test")
        bt.push_all(backup.BACKUP_DIR / a["name"])
    names = sorted(p.name for p in dest.iterdir())
    assert len(names) == 2 and names == sorted(names)[-2:] and not any(n.endswith(".part") for n in names)
    r = c.post(B + "/%s/push" % names[-1])
    assert r.status_code == 200 and r.json()["results"][0]["ok"] is True
    assert c.post(B + "/openplan-backup-20200101-000000.tar.gz/push").status_code == 404


def test_encrypted_target_and_fetch(c, tmp_path):
    dest = tmp_path / "enc"
    t = add(c, type="path", name="Verschlüsselt", path=str(dest), encrypt=True, passphrase="pw-123")
    b = backup_now(c)
    assert (dest / (b["name"] + ".enc")).is_file() and not (dest / b["name"]).exists()
    assert not is_targz(dest / (b["name"] + ".enc"))                                      # nicht lesbar
    items = c.get(B + "/targets/%s/items" % t["id"]).json()
    assert items[0]["encrypted"] is True
    (backup.BACKUP_DIR / b["name"]).unlink()                                              # lokal weg → vom Ziel holen
    r = c.post(B + "/targets/%s/fetch" % t["id"], json={"name": b["name"] + ".enc"})
    assert r.status_code == 200, r.text
    got = backup.BACKUP_DIR / b["name"]
    assert r.json()["name"] == b["name"] and is_targz(got) and backup.verify(got)["ok"]    # entschlüsselt, gültige Sicherung
    assert c.post(B + "/targets/%s/fetch" % t["id"], json={"name": b["name"] + ".enc"}).status_code == 409   # liegt schon lokal
    assert c.post(B + "/targets/%s/fetch" % t["id"], json={"name": "../etc/passwd"}).status_code == 404
    assert any(a["name"] for a in [{"name": b["name"]}]) and "Verschlüsselt" in str(c.get("/api/admin/audit?action=backup.target.fetch").json())


def test_failing_target_does_not_break_backup(c, tmp_path):
    blocker = tmp_path / "datei"
    blocker.write_text("x")
    t = add(c, type="path", name="Kaputt", path=str(blocker / "unter"))                  # unter einer Datei: nicht anlegbar
    good = add(c, type="path", name="Gut", path=str(tmp_path / "gut"))
    b = backup_now(c)                                                                    # Sicherung gelingt trotzdem
    assert (backup.BACKUP_DIR / b["name"]).is_file() and (tmp_path / "gut" / b["name"]).is_file()
    st = {x["name"]: x for x in c.get(B + "/targets").json()["items"]}
    assert st["Kaputt"]["last_ok"] is False and st["Kaputt"]["last_msg"] and st["Gut"]["last_ok"] is True
    assert "backup.target.error" in str(c.get("/api/admin/audit?action=backup.target.error").json())
    assert c.post(B + "/targets/%s/test" % t["id"]).status_code == 502
    off = c.put(B + "/targets/" + good["id"], json={"enabled": False}).json()
    assert off["enabled"] is False
    b2 = backup_now(c)
    assert not (tmp_path / "gut" / b2["name"]).exists()                                  # deaktiviertes Ziel wird übersprungen


def test_scheduled_backup_pushes(c, tmp_path):
    import datetime as dt
    t = add(c, type="path", name="NAS", path=str(tmp_path / "nas2"))
    db = database.connect()
    backup.save_settings(db, {"enabled": True, "hour": 0, "keep": 5})
    db.commit()
    db.close()
    res = backup.run_scheduled(dt.datetime.now().replace(hour=23, minute=59))
    assert res and (tmp_path / "nas2" / res["name"]).is_file() and stored(t["id"])["last_ok"] is True
    db = database.connect()
    backup.save_settings(db, {"enabled": False})
    db.commit()
    db.close()


# ── S3 und WebDAV über simulierte Server ──────────────────────────────────────

S3_NS = "http://s3.amazonaws.com/doc/2006-03-01/"


def fake_s3(store, seen):
    def handler(req: httpx.Request):
        seen.append(req)
        m = re.match(r"^/bucket/(.*)$", req.url.path)
        if not m:
            return httpx.Response(404, text="<Error><Message>no bucket</Message></Error>")
        key = m.group(1)
        if req.method == "PUT":
            store[key] = req.read()
            return httpx.Response(200)
        if req.method == "DELETE":
            store.pop(key, None)
            return httpx.Response(204)
        if req.method == "GET" and req.url.params.get("list-type") == "2":
            pre = req.url.params.get("prefix", "")
            body = "".join("<Contents><Key>%s</Key><Size>%d</Size><LastModified>2026-11-24T10:00:00.000Z</LastModified></Contents>" % (k, len(v))
                           for k, v in sorted(store.items()) if k.startswith(pre))
            return httpx.Response(200, text='<ListBucketResult xmlns="%s">%s<IsTruncated>false</IsTruncated></ListBucketResult>' % (S3_NS, body))
        if req.method == "GET":
            return httpx.Response(200, content=store[key]) if key in store else httpx.Response(404)
        return httpx.Response(405)
    return handler


def test_s3_target(c, monkeypatch):
    store, seen = {}, []
    monkeypatch.setattr(bt, "_client", lambda cfg: httpx.Client(transport=httpx.MockTransport(fake_s3(store, seen))))
    t = add(c, type="s3", name="S3", bucket="bucket", access_key="AKTEST", secret_key="SKTEST", endpoint="http://s3.example.test:9000",
            prefix="openplan/prod", keep=1)
    r_ = c.post(B + "/targets/%s/test" % t["id"])
    assert r_.status_code == 200, r_.text
    assert store == {}                                                                   # Testobjekt wurde wieder gelöscht
    b = backup_now(c)
    key = "openplan/prod/" + b["name"]
    assert key in store and "openplan.db" in tarfile.open(fileobj=io.BytesIO(store[key]), mode="r:gz").getnames()
    put = [r for r in seen if r.method == "PUT"][-1]
    assert put.headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=AKTEST/") and put.headers["host"] == "s3.example.test:9000"
    assert put.headers["x-amz-content-sha256"] == hashlib.sha256(store[key]).hexdigest()
    items = c.get(B + "/targets/%s/items" % t["id"]).json()
    assert [i["name"] for i in items] == [b["name"]] and items[0]["modified"] > 0
    (backup.BACKUP_DIR / b["name"]).unlink()
    assert c.post(B + "/targets/%s/fetch" % t["id"], json={"name": b["name"]}).status_code == 200 and is_targz(backup.BACKUP_DIR / b["name"])
    a = backup.create("neu")                                                             # Aufbewahrung 1: die neuere verdrängt die ältere
    bt.push_all(backup.BACKUP_DIR / a["name"])
    assert len(store) == 1 and key not in store
    err = c.put(B + "/targets/" + t["id"], json={"bucket": "falsch"}).json()
    assert err["bucket"] == "falsch"
    assert c.post(B + "/targets/%s/test" % t["id"]).status_code == 502                   # Meldung bei Fehlern


def test_webdav_target(c, monkeypatch):
    store, calls = {}, []

    def handler(req: httpx.Request):
        calls.append((req.method, req.url.path))
        name = req.url.path.rsplit("/", 1)[-1]
        if req.method == "MKCOL":
            return httpx.Response(201)
        if req.method == "PUT":
            store[name] = req.read()
            return httpx.Response(201)
        if req.method == "DELETE":
            store.pop(name, None)
            return httpx.Response(204)
        if req.method == "PROPFIND":
            rows = "".join('<d:response><d:href>/dav/sich/%s</d:href><d:propstat><d:prop><d:getcontentlength>%d</d:getcontentlength>'
                           '<d:getlastmodified>Tue, 24 Nov 2026 10:00:00 GMT</d:getlastmodified></d:prop></d:propstat></d:response>' % (k, len(v)) for k, v in store.items())
            return httpx.Response(207, text='<?xml version="1.0"?><d:multistatus xmlns:d="DAV:"><d:response><d:href>/dav/sich/</d:href></d:response>%s</d:multistatus>' % rows)
        if req.method == "GET":
            return httpx.Response(200, content=store[name])
        return httpx.Response(405)
    monkeypatch.setattr(bt, "_client", lambda cfg: httpx.Client(transport=httpx.MockTransport(handler)))
    t = add(c, type="webdav", name="Cloud", url="http://dav.example.test/dav", prefix="sich", user="u", password="p")
    r_ = c.post(B + "/targets/%s/test" % t["id"])
    assert r_.status_code == 200, r_.text
    b = backup_now(c)
    assert b["name"] in store and ("MKCOL", "/dav/sich/") in calls
    items = c.get(B + "/targets/%s/items" % t["id"]).json()
    assert [i["name"] for i in items] == [b["name"]] and items[0]["size"] == len(store[b["name"]])
    (backup.BACKUP_DIR / b["name"]).unlink()
    assert c.post(B + "/targets/%s/fetch" % t["id"], json={"name": b["name"]}).status_code == 200 and is_targz(backup.BACKUP_DIR / b["name"])
