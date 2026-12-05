"""Command line: slack-bulk-deactivate <command> ..., or python -m slack_bulk_deactivate."""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from . import __version__, browser, compare
from .config import resolve, user_config_file

EPILOG = f"""\
settings:
  Options you use every time (workspace, browser, ...) can go in a TOML file:
  ./slack-bulk-deactivate.toml, or {user_config_file()}
  or one named with --config. Options you type override it.

examples:
  slack-bulk-deactivate install-browser firefox
  slack-bulk-deactivate compare members.csv roster.csv -v
  slack-bulk-deactivate deactivate users.csv -w myteam                  # dry run
  slack-bulk-deactivate deactivate users.csv -w myteam --apply --confirm-each --limit 2
  slack-bulk-deactivate deactivate users.csv -w myteam --apply
"""


def install_browser(args) -> None:
    """Download a browser build for Playwright into this tool's own environment."""
    if args.name == "chrome":
        sys.exit(
            "Chrome isn't downloaded: install Google Chrome as usual, and the deactivate command uses it by default."
        )
    sys.exit(subprocess.call([sys.executable, "-m", "playwright", "install", args.name]))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="slack-bulk-deactivate",
        description="Bulk-deactivate Slack members from a CSV, for admins whose plan has no API for it.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True, metavar="command")

    d = sub.add_parser(
        "deactivate",
        help="deactivate the members listed in a CSV",
        description=browser.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    browser.add_arguments(d)
    d.set_defaults(func=browser.run, config_defaults=browser.CONFIG_DEFAULTS)

    c = sub.add_parser(
        "compare",
        help="list active members who aren't on a roster",
        description=compare.__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    compare.add_arguments(c)
    c.set_defaults(func=compare.run, config_defaults=compare.CONFIG_DEFAULTS)

    i = sub.add_parser("install-browser", help="download Firefox or Chromium for this tool to use")
    i.add_argument("name", choices=["firefox", "chromium", "chrome"])
    i.set_defaults(func=install_browser, config_defaults={})

    for s in (d, c):
        s.add_argument("--config", type=Path, help="settings file to use (see 'settings' in --help)")
    return p


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    if args.config_defaults:
        resolve(args, args.config_defaults)
    args.func(args)


if __name__ == "__main__":
    main()
