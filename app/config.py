import os
import sys
from pathlib import Path

if sys.platform == "win32":
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home())
else:
    base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")
DATA_DIR = base / "wb-manager-v2"
SESSION_PATH = DATA_DIR / "session.json"
PHONE = ""

AUTH_HOST = "https://r-point.wb.ru"
POINT_HOST = "https://point.wb.ru"
EMPLOYEE_STAT_HOST = "https://point-quality.wb.ru/employee-stat-v2/frontend"
RATING_HOST = "https://point-rating.wb.ru/external"

ORIGIN = "https://pvz-lk.wb.ru"
FALLBACK_APP_VERSION = "v9.7.372"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/128.0.0.0 Safari/537.36"
)

DEFAULT_DAYS = 30
MAX_DAYS = 30
