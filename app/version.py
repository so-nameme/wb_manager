from __future__ import annotations

import requests

from app.config import FALLBACK_APP_VERSION, ORIGIN, USER_AGENT


def fetch_app_version() -> str:
    try:
        response = requests.get(
            f"{ORIGIN}/assets/version.json",
            headers={
                "Accept": "application/json",
                "Cache-Control": "no-store",
                "User-Agent": USER_AGENT,
            },
            timeout=15,
        )
        response.raise_for_status()
        version = response.json().get("version")
        if version:
            return str(version)
    except Exception:
        pass
    return FALLBACK_APP_VERSION
