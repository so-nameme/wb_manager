from __future__ import annotations

from typing import Any

from app.client import WbClient, WbError
from app.config import AUTH_HOST, POINT_HOST
from app.session import save


def request_code(client: WbClient, *, resend: bool = False) -> dict[str, Any]:
    body = {
        "phone": client.session_data["phone"],
        "resend": resend,
        "device_uuid": client.session_data["device_uuid"],
    }
    payload = client.request("POST", f"{AUTH_HOST}/api/v1/login", json=body, auth=False)
    login_token, code_length = _extract_login_challenge(payload)
    if not login_token:
        raise WbError("Ответ логина не содержит временный token", payload=payload)
    client.session_data["login_token"] = login_token
    client.session_data["code_length"] = code_length
    save(client.session_data)
    return {"login_token": login_token, "code_length": code_length}


def confirm_code(client: WbClient, code: str) -> dict[str, Any]:
    login_token = client.session_data.get("login_token")
    if not login_token:
        raise WbError("Нет временного token. Сначала запросите код заново.")
    body = {
        "code": code,
        "token": login_token,
        "device_type": "DEVICE_WEB",
        "app_version": client.app_version,
        "device_name": "Windows",
    }
    payload = client.request(
        "POST",
        f"{AUTH_HOST}/api/v1/validate",
        json=body,
        auth=False,
    )
    tokens = _extract_tokens(payload)
    if not tokens:
        raise WbError("Ответ подтверждения не содержит токен доступа", payload=payload)
    _store_tokens(client, tokens)
    client.session_data["login_token"] = ""
    save(client.session_data)
    return tokens


def refresh_tokens(client: WbClient) -> dict[str, Any]:
    refresh = client.session_data.get("refresh_token")
    if not refresh:
        raise WbError("Нет refresh-токена")
    body = {"backoffice": False, "token": refresh}
    last_error: WbError | None = None
    for path in ("/api/v1/refresh", "/refresh/v1/do"):
        try:
            payload = client.request(
                "POST",
                f"{AUTH_HOST}{path}",
                json=body,
                auth=False,
            )
            tokens = _extract_tokens(payload)
            if tokens:
                _store_tokens(client, tokens)
                return tokens
            last_error = WbError("Ответ refresh не содержит токен", payload=payload)
        except WbError as exc:
            last_error = exc
    if last_error:
        raise last_error
    raise WbError("Не удалось обновить сессию")


def fetch_user(client: WbClient) -> dict[str, Any]:
    payload = client.request("GET", f"{POINT_HOST}/api/v2/user")
    user = _unwrap(payload)
    if isinstance(user, dict):
        client.session_data["user"] = user
        pickpoint = pickpoint_from_user(user)
        if pickpoint:
            client.session_data["pickpoint"] = pickpoint
        save(client.session_data)
        enrich_pickpoint(client)
        switch_pickpoint(client)
        return user
    raise WbError("Неожиданный ответ /api/v2/user", payload=payload)


def switch_pickpoint(client: WbClient) -> dict[str, Any]:
    pickpoint = client.session_data.get("pickpoint") or {}
    pp_id = pickpoint.get("id")
    if not pp_id:
        return {}
    try:
        payload = client.request("GET", f"{POINT_HOST}/api/v2/pickpoint/{pp_id}/switch")
    except WbError:
        return {}
    tokens = _extract_tokens(payload)
    if tokens:
        _store_tokens(client, tokens)
    return tokens


def _store_tokens(client: WbClient, tokens: dict[str, Any]) -> None:
    client.session_data["access_token"] = tokens.get("access_token") or ""
    client.session_data["refresh_token"] = tokens.get("refresh_token") or ""
    client.session_data["ws_token"] = tokens.get("ws_token") or ""
    save(client.session_data)


def _extract_login_challenge(payload: Any) -> tuple[str, int]:
    data = payload if isinstance(payload, dict) else {}
    token = data.get("data")
    code_length = data.get("code_length")
    if not token and isinstance(data.get("payload"), dict):
        inner = data["payload"]
        token = inner.get("data") or inner.get("token")
        code_length = inner.get("code_length") or code_length
    if not token and isinstance(data.get("result"), dict):
        inner = data["result"]
        token = inner.get("data") or inner.get("token")
        code_length = inner.get("code_length") or code_length
    if isinstance(token, dict):
        token = token.get("token") or token.get("data")
    try:
        length = int(code_length) if code_length else 6
    except (TypeError, ValueError):
        length = 6
    return str(token or ""), length


def _extract_tokens(payload: Any) -> dict[str, str]:
    data = _unwrap(payload)
    if not isinstance(data, dict):
        return {}

    access = _token_value(data.get("access") or data.get("access_token") or data.get("token"))
    refresh = _token_value(data.get("refresh") or data.get("refresh_token"))
    ws_token = _token_value(data.get("ws_access") or data.get("ws_token"))
    if not access and isinstance(data.get("payload"), dict):
        return _extract_tokens(data["payload"])
    if not access:
        return {}
    return {
        "access_token": access,
        "refresh_token": refresh,
        "ws_token": ws_token,
    }


def _token_value(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("token") or "")
    if value:
        return str(value)
    return ""


def _unwrap(payload: Any) -> Any:
    if not isinstance(payload, dict):
        return payload
    for key in ("payload", "data"):
        inner = payload.get(key)
        if isinstance(inner, (dict, list)):
            return inner
    return payload


def pickpoint_from_user(user: dict[str, Any]) -> dict[str, Any]:
    roles = user.get("roles")
    if isinstance(roles, list):
        for role in roles:
            if isinstance(role, dict) and role.get("pickpoint_id"):
                return {
                    "id": role.get("pickpoint_id"),
                    "external_id": role.get("external_id") or role.get("office_id") or "",
                    "name": role.get("name") or "",
                }
    for key in ("active_pickpoint", "pickpoints", "offices", "pickpoint"):
        value = user.get(key)
        if isinstance(value, list) and value:
            item = value[0]
            if isinstance(item, dict):
                return {
                    "id": item.get("id") or item.get("pickpoint_id"),
                    "external_id": item.get("external_id") or item.get("office_id") or "",
                    "name": item.get("name") or item.get("address") or "",
                }
        if isinstance(value, dict):
            return {
                "id": value.get("id") or value.get("pickpoint_id"),
                "external_id": value.get("external_id") or value.get("office_id") or "",
                "name": value.get("name") or "",
            }
    if user.get("pickpoint_id"):
        return {"id": user.get("pickpoint_id"), "external_id": "", "name": ""}
    return {}


def enrich_pickpoint(client: WbClient) -> dict[str, Any]:
    pickpoint = client.session_data.get("pickpoint") or {}
    try:
        payload = client.request("GET", f"{POINT_HOST}/api/v2/pickpoint/list")
    except WbError:
        return pickpoint
    items = payload.get("data") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return pickpoint
    wanted = pickpoint.get("id")
    chosen = None
    for item in items:
        if not isinstance(item, dict):
            continue
        if wanted and str(item.get("id")) == str(wanted):
            chosen = item
            break
        if not wanted and chosen is None:
            chosen = item
    if not chosen:
        return pickpoint
    pickpoint = {
        "id": chosen.get("id") or wanted,
        "external_id": chosen.get("external_id") or chosen.get("office_id") or "",
        "name": chosen.get("name") or pickpoint.get("name") or "",
    }
    client.session_data["pickpoint"] = pickpoint
    save(client.session_data)
    return pickpoint
