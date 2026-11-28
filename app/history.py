"""Local feedback archive, scoped by employee and pickup point."""
import hashlib
import json
import sqlite3
from contextlib import closing

from requests import RequestException

from app.auth import switch_pickpoint
from app.config import DATA_DIR
from app.rating import _aggregated_feedbacks, _employee_feedbacks, _full_feedbacks, _parse_dt



def timestamp(row):
    for key in ("rate_dt", "rate_date", "date", "created_at", "created"):
        parsed = _parse_dt(row.get(key))
        if parsed:
            return parsed.astimezone()
    return None


def unpack(payload):
    if isinstance(payload, dict):
        for key in ("data", "items", "feedbacks", "list", "payload"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return payload if isinstance(payload, list) else None


def fetch(call, *args):
    try:
        return call(*args)
    except RequestException:
        return None


def load_history(client, start, end):
    profile = client.session_data.get("user") or {}
    point = client.session_data.get("pickpoint") or {}
    employee = profile.get("user_id") or profile.get("id")
    if not employee or not point.get("id"):
        raise ValueError("Не удалось определить сотрудника или ПВЗ.")
    scope = json.dumps([str(employee), str(point["id"])])
    DATA_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = DATA_DIR / "reviews.sqlite3"
    path.touch(mode=0o600, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=20)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS reviews(scope, id, day, body, PRIMARY KEY(scope,id))")
        def store(rows, preferred=False):
            dates = []
            for row in rows:
                if not isinstance(row, dict):
                    continue
                dt = timestamp(row)
                if not dt:
                    continue
                d = dt.date()
                dates.append(d)
                key = row.get("id") or hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
                found = db.execute("SELECT body FROM reviews WHERE scope=? AND id=?", (scope,key)).fetchone()
                old = json.loads(found[0]) if found else {}
                lower, higher = (old,row) if preferred else (row,old)
                merged = {**lower, **{k:v for k,v in higher.items() if v not in (None,"",[])}}
                db.execute("INSERT OR REPLACE INTO reviews VALUES (?,?,?,?)",
                           (scope,key,d.isoformat(),json.dumps(merged,ensure_ascii=False)))
            return dates

        latest = fetch(_employee_feedbacks, client,point)
        if isinstance(latest,dict) and latest.get("_status") in (401,403):
            fetch(switch_pickpoint,client)
            latest = fetch(_employee_feedbacks,client,point)
        rows = unpack(latest)
        if rows:
            store(rows, preferred=True)
        historical = unpack(fetch(_full_feedbacks, client, employee, start.isoformat(), end.isoformat()))
        if historical is not None:
            store(historical)
        online = rows is not None or historical is not None
        if not online:
            fallback = unpack(fetch(_aggregated_feedbacks, client, employee, point["id"]))
            if fallback is not None:
                store(fallback)
                online = True
        records = [json.loads(s) for s, in db.execute(
            "SELECT body FROM reviews WHERE scope=? AND day BETWEEN ? AND ?",
            (scope,start.isoformat(),end.isoformat()))]
        records.sort(key=timestamp,reverse=True)
        return records, online
