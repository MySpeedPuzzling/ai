"""`msp-ai` command line. Jobs register here as they are built (docs/roadmap.md)."""

from __future__ import annotations

import argparse
import logging
import sys

from . import __version__
from .config import Settings, TokenMissing


def _check(settings: Settings) -> int:
    print(f"msp-ai {__version__}")
    print(f"base url   {settings.base_url}")
    print(f"home       {settings.home}")
    try:
        settings.token()
        print("token      present")
    except TokenMissing as e:
        print(f"token      MISSING - {e}")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msp-ai")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="show settings and whether the internal API token is available (never its value)")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    settings = Settings.from_env()
    if args.command == "check":
        return _check(settings)
    return 2


if __name__ == "__main__":
    sys.exit(main())
