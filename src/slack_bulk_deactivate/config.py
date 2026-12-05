"""Settings: command-line options, then a TOML config file, then built-in defaults."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path

from platformdirs import user_config_path, user_data_path

APP = "slack-bulk-deactivate"
LOCAL_CONFIG = Path(f"{APP}.toml")
KEYS = {"workspace", "admin_url", "browser", "profile_dir", "column", "out_dir", "exceptions"}
BROWSERS = ("chrome", "firefox", "chromium")


def user_config_file() -> Path:
    """The per-user config file, e.g. ~/.config/slack-bulk-deactivate/config.toml on Linux."""
    return user_config_path(APP, appauthor=False) / "config.toml"


def default_profile_dir(browser: str) -> Path:
    """Where the browser profile (and so the Slack sign-in) is kept between runs."""
    return user_data_path(APP, appauthor=False) / browser


def find_config(explicit: Path | None) -> Path | None:
    """--config if given, else ./slack-bulk-deactivate.toml, else the per-user file."""
    if explicit is not None:
        if not explicit.exists():
            sys.exit(f"Config file {explicit} not found.")
        return explicit
    for candidate in (LOCAL_CONFIG, user_config_file()):
        if candidate.exists():
            return candidate
    return None


def load_config(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    try:
        cfg = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as e:
        sys.exit(f"Couldn't read {path}: {e}")
    unknown = set(cfg) - KEYS
    if unknown:
        sys.exit(f"Unknown setting(s) in {path}: {sorted(unknown)}. Known: {sorted(KEYS)}")
    return {k: str(v) for k, v in cfg.items()}


def resolve(args, defaults: dict) -> Path | None:
    """Fill every option the user didn't type from the config file, then from defaults.

    Options that can come from the config default to None in argparse, so
    'not typed' is distinguishable from 'typed the default value'.
    """
    path = find_config(getattr(args, "config", None))
    cfg = load_config(path)
    for key, default in defaults.items():
        if getattr(args, key, None) is None:
            value = cfg.get(key, default)
            if value is not None and key in ("profile_dir", "out_dir", "exceptions"):
                value = Path(value).expanduser()
            setattr(args, key, value)
    if getattr(args, "browser", None) not in (None, *BROWSERS):
        sys.exit(f"browser must be one of {', '.join(BROWSERS)}, not '{args.browser}'")
    return path
