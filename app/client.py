from __future__ import annotations

from typing import Any

import requests

from app.config import FALLBACK_APP_VERSION, ORIGIN, USER_AGENT


class WbError(RuntimeError):
    def __init__(self, message: str, status: int | None = None, payload: Any = None):
        super().__init__(message)
        self.status = status
        self.payload = payload


class WbClient:
    def __init__(self, session_data: dict[str, Any], app_version: str = FALLBACK_APP_VERSION):
        self.session_data = session_data
        self.app_version = app_version
        self.http = requests.Session()
        self.http.headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Content-Type": "application/json",
                "Origin": ORIGIN,
                "Referer": f"{ORIGIN}/",
                "User-Agent": USER_AGENT,
                "X-App-Type": "prod",
                "X-App-Version": app_version,
            }
        )

    def _apply_auth(self) -> None:
        token = self.session_data.get("access_token") or ""
        if token:
            self.http.headers["X-Token"] = token
            self.http.headers["token"] = token
        else:
            self.http.headers.pop("X-Token", None)
            self.http.headers.pop("token", None)

        pickpoint = self.session_data.get("pickpoint") or {}
        pp_id = pickpoint.get("id")
        if pp_id:
            self.http.headers["X-PickPoint-Id"] = str(pp_id)
        else:
            self.http.headers.pop("X-PickPoint-Id", None)
        self.http.headers.pop("X-PickPoint-External-Id", None)

    def request(
        self,
        method: str,
        url: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        auth: bool = True,
    ) -> Any:
        if auth:
            self._apply_auth()
        response = self.http.request(
            method,
            url,
            json=json,
            params=params,
            headers=headers,
            timeout=40,
        )
        payload: Any
        try:
            payload = response.json()
        except ValueError:
            payload = response.text

        if response.status_code >= 400:
            raise WbError(
                _error_text(response.status_code, payload),
                status=response.status_code,
                payload=payload,
            )
        return payload


def _error_text(status: int, payload: Any) -> str:
    if isinstance(payload, dict):
        for key in ("error", "message", "detail", "msg"):
            value = payload.get(key)
            if isinstance(value, dict):
                value = value.get("message") or value.get("code") or value
            if value:
                return f"HTTP {status}: {value}"
        return f"HTTP {status}: {payload}"
    text = str(payload).strip()
    return f"HTTP {status}: {text or 'unknown error'}"
