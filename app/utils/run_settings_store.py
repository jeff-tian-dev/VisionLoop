"""Run page choices (JSON) under LOCALAPPDATA\\ClashAutoLoot, next to ``settings.json``.

Saved when the window closes and when a run starts, so the next launch opens with the
same toggles. The payload is a plain dict owned by the Run page; values that no longer
match a control (renamed strategy, wrong type) are ignored there, so a stale file can
never stop the app from opening.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from app.utils.common import ensure_dir, get_user_app_data_dir

RUN_SETTINGS_FILENAME = "run_settings.json"


def get_run_settings_path() -> Path:
    dest = get_user_app_data_dir() / RUN_SETTINGS_FILENAME
    ensure_dir(dest.parent)
    return dest


def load_run_settings() -> Dict[str, Any]:
    path = get_run_settings_path()
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {}
    return raw if isinstance(raw, dict) else {}


def save_run_settings(state: Dict[str, Any]) -> None:
    path = get_run_settings_path()
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)
