from __future__ import annotations

import json
import os
import tempfile
import uuid
from pathlib import Path
from typing import Any

from app.config import DATA_DIR, PHONE, SESSION_PATH


def _empty() -> dict[str, Any]:
    return {
        "phone": PHONE,
        "device_uuid": str(uuid.uuid4()),
        "access_token": "",
        "refresh_token": "",
        "ws_token": "",
        "login_token": "",
        "code_length": 6,
        "user": {},
        "pickpoint": {},
    }


def load() -> dict[str, Any]:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not SESSION_PATH.exists():
        session = _empty()
        save(session)
        return session
    raw = json.loads(SESSION_PATH.read_text(encoding="utf-8"))
    session = _empty()
    session.update(raw)
    if not session.get("device_uuid"):
        session["device_uuid"] = str(uuid.uuid4())
        save(session)
    return session


def save(session: dict[str, Any]) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=DATA_DIR, delete=False) as file:
        path = Path(file.name)
        try:
            json.dump(session, file, ensure_ascii=False, indent=2)
            file.flush()
            file.close()
            os.replace(path, SESSION_PATH)
        finally:
            path.unlink(missing_ok=True)
    return SESSION_PATH


def clear_tokens(session: dict[str, Any]) -> dict[str, Any]:
    session["access_token"] = ""
    session["refresh_token"] = ""
    session["ws_token"] = ""
    session["login_token"] = ""
    session["user"] = {}
    session["pickpoint"] = {}
    save(session)
    return session
