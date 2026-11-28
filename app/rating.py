from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

from app.client import WbClient, WbError
from app.config import DEFAULT_DAYS, MAX_DAYS, POINT_HOST, RATING_HOST


def collect_rating(client: WbClient, days: int = DEFAULT_DAYS) -> dict[str, Any]:
    days = min(max(int(days), 1), MAX_DAYS)
    date_from, date_to = _period(days)
    user = client.session_data.get("user") or {}
    pickpoint = client.session_data.get("pickpoint") or {}
    if not pickpoint.get("id"):
        from app.auth import pickpoint_from_user
        from app.session import save

        pickpoint = pickpoint_from_user(user)
        if pickpoint:
            client.session_data["pickpoint"] = pickpoint
            save(client.session_data)

    employee_id = user.get("user_id") or user.get("id")
    pickpoint_id = pickpoint.get("id")

    feedbacks = _employee_feedbacks(client, pickpoint)
    if _is_error(feedbacks):
        from app.auth import switch_pickpoint

        switch_pickpoint(client)
        feedbacks = _employee_feedbacks(client, pickpoint)
    if _is_error(feedbacks):
        feedbacks = _full_feedbacks(client, employee_id, date_from, date_to)
    if _is_error(feedbacks):
        feedbacks = _aggregated_feedbacks(client, employee_id, pickpoint_id)
    return {
        "date_from": date_from,
        "date_to": date_to,
        "days": days,
        "employee_id": employee_id,
        "pickpoint_id": pickpoint_id,
        "feedbacks": feedbacks,
    }


def _employee_feedbacks(client: WbClient, pickpoint: dict[str, Any]) -> Any:
    external_id = pickpoint.get("external_id")
    if not external_id:
        return {"_error": "Нет внешнего id ПВЗ"}
    params = {"filter.pickpoint_id": external_id}
    return _safe(
        client,
        "GET",
        f"{RATING_HOST}/api/v1/feedbacks/employee?{urlencode(params)}",
        headers={"X-PickPoint-External-Id": str(external_id)},
    )


def _full_feedbacks(
    client: WbClient,
    employee_id: Any,
    date_from: str,
    date_to: str,
) -> Any:
    if not employee_id:
        return {"_error": "В профиле отсутствует ID сотрудника"}
    params: dict[str, Any] = {
        "filter.date_from": date_from,
        "filter.date_to": date_to,
    }
    if employee_id:
        params["filter.userId"] = employee_id
    return _safe(
        client,
        "GET",
        f"{RATING_HOST}/api/v1/feedbacks/pickpoint?{urlencode(params)}",
    )


def _aggregated_feedbacks(
    client: WbClient,
    employee_id: Any,
    pickpoint_id: Any,
) -> Any:
    params: dict[str, Any] = {}
    if pickpoint_id:
        params["filter.pickpoint_id"] = pickpoint_id
    if employee_id:
        params["user_id"] = employee_id
    return _safe(
        client,
        "GET",
        f"{POINT_HOST}/api/v2/pickpoint/employee/feedback-aggregated?{urlencode(params)}",
    )


def _is_error(payload: Any) -> bool:
    if payload is None:
        return True
    return isinstance(payload, dict) and "_error" in payload


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    text = str(value).replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()
    return parsed


def _period(days: int) -> tuple[str, str]:
    end = date.today()
    start = end - timedelta(days=max(days, 1))
    return start.isoformat(), end.isoformat()


def _safe(
    client: WbClient,
    method: str,
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    try:
        return client.request(method, url, params=params, headers=headers)
    except WbError as exc:
        return {"_error": str(exc), "_status": exc.status, "_payload": exc.payload}
