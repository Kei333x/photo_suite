"""Impostazioni persistenti in %APPDATA%\\PhotoSuite\\settings.json."""
import json
import os

DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "PhotoSuite")
PATH = os.path.join(DIR, "settings.json")

DEFAULTS = {
    "api_key": "",
    "model": "google/gemini-2.5-flash",
    "appearance": "dark",
    "recursive": False,
    "convert": {},
    "collage": {},
}


def load():
    data = dict(DEFAULTS)
    try:
        with open(PATH, encoding="utf-8") as f:
            data.update(json.load(f))
    except (OSError, ValueError):
        pass
    if not data["api_key"]:
        data["api_key"] = os.environ.get("OPENROUTER_API_KEY", "")
    return data


def save(data):
    env_key = os.environ.get("OPENROUTER_API_KEY", "")
    if env_key and data.get("api_key") == env_key:
        data = {**data, "api_key": ""}
    os.makedirs(DIR, exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
