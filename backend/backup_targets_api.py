"""Verwaltung → Backup → Externe Sicherungsziele (nur Administratoren). Logik in ``backup_targets.py``."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

import audit
import backup
import backup_targets as bt
from auth import require_admin
from database import get_db

router = APIRouter(prefix="/api/admin/backup")


class TargetIn(BaseModel):
    type: Optional[str] = Field(default=None, max_length=10)
    name: Optional[str] = Field(default=None, max_length=80)
    enabled: Optional[bool] = None
    keep: Optional[int] = Field(default=None, ge=1, le=365)
    encrypt: Optional[bool] = None
    passphrase: Optional[str] = Field(default=None, max_length=200)
    verify_tls: Optional[bool] = None
    ca_pem: Optional[str] = Field(default=None, max_length=20000)
    path: Optional[str] = Field(default=None, max_length=300)
    endpoint: Optional[str] = Field(default=None, max_length=300)
    region: Optional[str] = Field(default=None, max_length=60)
    bucket: Optional[str] = Field(default=None, max_length=120)
    prefix: Optional[str] = Field(default=None, max_length=200)
    access_key: Optional[str] = Field(default=None, max_length=200)
    secret_key: Optional[str] = Field(default=None, max_length=300)
    path_style: Optional[bool] = None
    url: Optional[str] = Field(default=None, max_length=300)
    user: Optional[str] = Field(default=None, max_length=120)
    password: Optional[str] = Field(default=None, max_length=300)


class FetchIn(BaseModel):
    name: str = Field(max_length=120)


@router.get("/targets")
def list_targets(_=Depends(require_admin), db=Depends(get_db, scope="function")):
    return {"types": bt.TYPES, "items": bt.list_public(db)}


@router.post("/targets", status_code=201)
def create_target(body: TargetIn, user=Depends(require_admin), db=Depends(get_db, scope="function")):
    out = bt.save(db, body.model_dump(exclude_none=True))
    audit.log(db, user, "backup.target.create", "%s (%s)" % (out["name"], out["type"]))
    return out


@router.put("/targets/{tid}")
def update_target(tid: str, body: TargetIn, user=Depends(require_admin), db=Depends(get_db, scope="function")):
    out = bt.save(db, body.model_dump(exclude_none=True), tid)
    audit.log(db, user, "backup.target.update", "%s (%s)" % (out["name"], out["type"]))
    return out


@router.delete("/targets/{tid}")
def delete_target(tid: str, user=Depends(require_admin), db=Depends(get_db, scope="function")):
    name = bt.get(db, tid)["name"]
    bt.delete(db, tid)
    audit.log(db, user, "backup.target.delete", name)
    return {"ok": True}


@router.post("/targets/{tid}/test")
def test_target(tid: str, _=Depends(require_admin), db=Depends(get_db, scope="function")):
    return bt.test(db, tid)


@router.get("/targets/{tid}/items")
def target_items(tid: str, _=Depends(require_admin), db=Depends(get_db, scope="function")):
    return bt.remote_items(db, tid)


@router.post("/targets/{tid}/fetch")
def fetch_from_target(tid: str, body: FetchIn, request: Request, user=Depends(require_admin), db=Depends(get_db, scope="function")):
    """Sicherung vom Ziel in den lokalen Sicherungsordner holen (entschlüsselt); Wiederherstellung dann offline per CLI."""
    p = bt.fetch(db, tid, body.name)
    audit.log(db, user, "backup.target.fetch", "%s von %s" % (p.name, bt.get(db, tid)["name"]), audit.ip_of(request))
    return {"name": p.name, "size": p.stat().st_size}


@router.post("/{name}/push")
def push_backup(name: str, request: Request, target: Optional[str] = None, user=Depends(require_admin), db=Depends(get_db, scope="function")):
    """Eine vorhandene Sicherung (erneut) auf alle aktiven bzw. das angegebene Ziel übertragen."""
    try:
        p = backup.path_of(name)
    except FileNotFoundError:
        raise HTTPException(404, "Sicherung nicht gefunden")
    res = bt.push_all(p, target, db=db, actor=user["username"])
    if not res:
        raise HTTPException(409, "Kein aktives Sicherungsziel eingerichtet")
    audit.log(db, user, "backup.push", "%s: %s" % (name, "; ".join("%s: %s" % (r["target"], "ok" if r["ok"] else "Fehler") for r in res)), audit.ip_of(request))
    return {"results": res}
