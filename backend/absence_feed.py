"""Abwesenheits-Feed für Fremdsysteme (Strippenwerk): ``GET /api/absences?start=&end=``.

Liefert die persönlichen Abwesenheiten (``user_absences``) aller aktiven Benutzer, die sich mit dem Zeitraum überschneiden. Nur mit einem
API-Token, dem in Verwaltung → API-Zugänge die Freigabe „Abwesenheiten“ gegeben wurde (``api_tokens.absences``); angemeldete Benutzer und
Tokens ohne Freigabe bekommen 403. Datenschutz: Krankheit wird als ``other`` ausgegeben, Notizen gar nicht.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from auth import current_user
from database import get_db

router = APIRouter(prefix="/api")
MAX_DAYS = 800                    # größter abfragbarer Zeitraum


@router.get("/absences")
def absence_feed(start: Optional[date] = None, end: Optional[date] = None, user=Depends(current_user), db=Depends(get_db, scope="function")):
    tok = user.get("token")
    if not tok or not tok.get("absences"):
        raise HTTPException(403, "Dafür braucht der API-Zugang die Freigabe „Abwesenheiten“ (Verwaltung → API-Zugänge)")
    start = start or date.today()
    end = end or start + timedelta(days=365)
    if end < start:
        raise HTTPException(422, "Das Ende liegt vor dem Beginn")
    if (end - start).days > MAX_DAYS:
        raise HTTPException(422, "Der Zeitraum darf höchstens %d Tage umfassen" % MAX_DAYS)
    rows = db.execute(
        "SELECT a.id, u.username, u.display_name, u.email, a.start_date, a.end_date, a.kind FROM user_absences a "
        "JOIN users u ON u.id=a.user_id WHERE u.auth_source != 'service' AND a.end_date >= ? AND a.start_date <= ? "
        "ORDER BY a.start_date, a.id", (start.isoformat(), end.isoformat())).fetchall()
    return {"start": start.isoformat(), "end": end.isoformat(),
            "absences": [{"id": r["id"], "username": r["username"], "display_name": r["display_name"], "email": r["email"] or "",
                          "start_date": r["start_date"], "end_date": r["end_date"], "kind": "other" if r["kind"] == "sick" else r["kind"]}
                         for r in rows]}
