"""Sitzungsliste: jede Anmeldung (JWT) bekommt eine Zeile in ``sessions``; deren Kennung steckt als ``sid`` im Token.

So sieht jeder Benutzer seine aktiven Anmeldungen (Gerät, IP, seit wann, zuletzt aktiv) und kann einzelne oder alle anderen beenden.
Eine beendete Sitzung wird beim nächsten Aufruf abgewiesen (``auth.current_user``). Tokens ohne ``sid`` (vor 0.17.0 ausgestellt) gelten bis zu ihrem
Ablauf weiter und erscheinen nicht in der Liste. Passwortwechsel, Passwort-Reset und „Sitzungen beenden“ (Admin) löschen alle Sitzungen des Benutzers.
Das Router-Modul stellt ``/api/auth/sessions`` bereit.
"""
from __future__ import annotations

import re
import secrets
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request

import audit
from auth import current_user
from config import TOKEN_TTL_HOURS
from database import get_db

router = APIRouter(prefix="/api/auth/sessions")
TOUCH_SECONDS = 60                   # „zuletzt aktiv“ höchstens so oft schreiben


def start(db, user_id: int, request: Optional[Request] = None) -> str:
    """Neue Sitzung anlegen (abgelaufene des Benutzers werden dabei entfernt). Liefert die Sitzungskennung für das Token."""
    sid = secrets.token_urlsafe(12)
    ip = audit.ip_of(request) if request is not None else ""
    ua = (request.headers.get("user-agent", "") if request is not None else "")[:300]
    db.execute("DELETE FROM sessions WHERE user_id=? AND last_seen < datetime('now', ?)", (user_id, "-%d hours" % (TOKEN_TTL_HOURS + 1)))
    db.execute("INSERT INTO sessions(id, user_id, ip, user_agent) VALUES (?,?,?,?)", (sid, user_id, ip, ua))
    return sid


def check(db, user_id: int, sid: str) -> bool:
    """Gibt es die Sitzung noch? Aktualisiert „zuletzt aktiv“ (gedrosselt)."""
    row = db.execute("SELECT (last_seen <= datetime('now', ?)) AS stale FROM sessions WHERE id=? AND user_id=?", ("-%d seconds" % TOUCH_SECONDS, sid, user_id)).fetchone()
    if not row:
        return False
    if row["stale"]:
        db.execute("UPDATE sessions SET last_seen=datetime('now') WHERE id=?", (sid,))
    return True


def end_all(db, user_id: int) -> int:
    return db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,)).rowcount


def device(ua: str) -> str:
    """Kurzform „Browser auf System“ aus dem User-Agent."""
    ua = ua or ""
    browser = next((n for rx, n in ((r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"Firefox/", "Firefox"), (r"Chrome/", "Chrome"), (r"Safari/", "Safari"),
                                    (r"curl/", "curl"), (r"python|httpx|requests", "Skript")) if re.search(rx, ua)), "Unbekannt")
    system = next((n for rx, n in ((r"Windows", "Windows"), (r"Android", "Android"), (r"iPhone|iPad|iOS", "iOS"), (r"Mac OS X|Macintosh", "macOS"), (r"Linux|X11", "Linux")) if re.search(rx, ua)), "")
    return browser + (" auf " + system if system else "")


def _rows(db, user_id: int, current: Optional[str]) -> List[Dict[str, Any]]:
    return [{"id": r["id"], "device": device(r["user_agent"]), "ip": r["ip"], "created_at": r["created_at"], "last_seen": r["last_seen"], "current": r["id"] == current}
            for r in db.execute("SELECT * FROM sessions WHERE user_id=? ORDER BY last_seen DESC", (user_id,))]


@router.get("")
def my_sessions(user=Depends(current_user), db=Depends(get_db, scope="function")):
    return {"sessions": _rows(db, user["id"], user.get("sid"))}


@router.post("/logout-others")
def logout_others(request: Request, user=Depends(current_user), db=Depends(get_db, scope="function")):
    """Alle anderen Anmeldungen beenden (z. B. nach Verlust eines Geräts); diese bleibt bestehen."""
    n = db.execute("DELETE FROM sessions WHERE user_id=? AND id != ?", (user["id"], user.get("sid") or "")).rowcount
    audit.log(db, user, "sessions.logout_others", "%d andere Anmeldung(en) beendet" % n, audit.ip_of(request))
    return {"ended": n, "sessions": _rows(db, user["id"], user.get("sid"))}


@router.delete("/{sid}")
def end_one(sid: str, request: Request, user=Depends(current_user), db=Depends(get_db, scope="function")):
    """Eine eigene Anmeldung beenden (auch die aktuelle = abmelden)."""
    n = db.execute("DELETE FROM sessions WHERE id=? AND user_id=?", (sid, user["id"])).rowcount
    if not n:
        raise HTTPException(404, "Anmeldung nicht gefunden")
    audit.log(db, user, "sessions.end", "Anmeldung beendet%s" % (" (eigene, aktuelle)" if sid == user.get("sid") else ""), audit.ip_of(request))
    return {"ok": True, "sessions": _rows(db, user["id"], user.get("sid"))}
