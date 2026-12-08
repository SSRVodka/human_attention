"""Process configuration: environment > local TOML > caller defaults."""

import os
from functools import lru_cache
from pathlib import Path
import tomllib


@lru_cache(maxsize=4)
def _file(path):
    location = Path(path)
    if not location.exists():
        if "HUMAN_ATTENTION_CONFIG" in os.environ:
            raise ValueError("Configured server TOML file does not exist")
        return {}
    try:
        values = tomllib.loads(location.read_text())
    except (OSError, tomllib.TOMLDecodeError):
        raise ValueError(
            "Cannot read server TOML configuration; check its syntax and permissions"
        ) from None
    if any(
        not key.isupper() or not isinstance(value, (str, int, float, bool, dict))
        for key, value in values.items()
    ):
        raise ValueError(
            "Server TOML requires uppercase option names and scalar or table values"
        )
    return values


def get(name, default=None):
    path = os.getenv(
        "HUMAN_ATTENTION_CONFIG",
        str(Path(__file__).resolve().parents[1] / "server.local.toml"),
    )
    values = _file(path)
    value = os.environ.get(name, values.get(name, default))
    return str(value) if value is not None else None


def required(name):
    value = get(name)
    if not value:
        raise ValueError(f"Configure {name} on the server")
    return value


def provider_unavailable(kind):
    if kind == "x" and not get("APIFY_TOKEN", "").strip():
        return "Configure APIFY_TOKEN in server.local.toml or the server environment, then restart API and workers."
    return None


def section(name):
    path = os.getenv(
        "HUMAN_ATTENTION_CONFIG",
        str(Path(__file__).resolve().parents[1] / "server.local.toml"),
    )
    value = _file(path).get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a TOML table")
    return value


def budget(value):
    if value is None or value == "":
        return None
    number = int(value)
    if number < 0:
        raise ValueError("Budgets must be nonnegative or omitted")
    return number


def ai_module(mode):
    prefix = "SYSTEM1" if mode == "openjev" else "LLM"
    return {
        "mode": mode if get(prefix + "_ENABLED", "false").lower() == "true" else "off",
        "model": get(prefix + "_MODEL", ""),
        "base": get(prefix + "_BASE_URL", ""),
        "credential": prefix + "_API_KEY",
        "input_chars": budget(get(prefix + "_INPUT_CHARS", get("AI_INPUT_CHARS"))),
    }
