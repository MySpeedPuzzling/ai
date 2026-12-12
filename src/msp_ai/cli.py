"""`msp-ai` command line. Jobs register here as they are built (docs/roadmap.md)."""

from __future__ import annotations

import argparse
import logging
import sys

import httpx

from . import __version__
from .api import InternalApi
from .config import Settings, TokenMissing


def _check(settings: Settings) -> int:
    print(f"msp-ai {__version__}")
    print(f"base url   {settings.base_url}")
    print(f"forwarded  {settings.forwarded_host or '-'}")
    print(f"home       {settings.home}")
    try:
        settings.token()
        print("token      present")
    except TokenMissing as e:
        print(f"token      MISSING - {e}")
        return 1
    return 0


def _probe(settings: Settings) -> int:
    """Network path only, no token: an export without credentials must answer 401 (not 301/400/404)."""
    response = httpx.get(
        f"{settings.base_url}/internal-api/ai/exports/solves",
        headers=settings.forwarded_headers,
        timeout=10,
        follow_redirects=False,
    )
    print(f"probe {settings.base_url} -> HTTP {response.status_code}")
    return 0 if response.status_code == 401 else 1


def _api(settings: Settings) -> InternalApi:
    return InternalApi(settings.base_url, settings.token, extra_headers=settings.forwarded_headers, timeout=900.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msp-ai")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="show settings and whether the internal API token is available (never its value)")
    sub.add_parser("probe", help="unauthenticated request to an export: expects HTTP 401 (network path check)")
    sub.add_parser("export-check", help="pull every export, count records, compare with the previous run")
    sub.add_parser("snapshot", help="pull every export into a dated, compressed snapshot on the volume, with checks")
    sub.add_parser("baselines", help="measure the bars shadow models must beat on the newest snapshot (aggregates)")
    sub.add_parser("taste", help="taste model v0 in shadow mode: fit, measure against popularity, store shadow picks")
    sub.add_parser("residual-lab", help="learn the shown model's residuals on a time split, report what would help")
    sub.add_parser("scoreboard", help="score every prediction model on recent real results (v8 vs v9 …), aggregates")
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = Settings.from_env()
    if args.command == "check":
        return _check(settings)
    if args.command == "probe":
        return _probe(settings)
    if args.command == "export-check":
        from .jobs import export_check

        api = _api(settings)
        try:
            export_check.run(api, settings.state_dir / "export-counts.json")
        finally:
            api.close()
        return 0
    if args.command == "snapshot":
        from .jobs import snapshot

        api = _api(settings)
        try:
            snapshot.run(api, settings.home / "snapshots")
        finally:
            api.close()
        return 0
    if args.command == "baselines":
        import json

        from .jobs import baselines
        from .snapshots import latest

        report = baselines.run(latest(settings.home / "snapshots"), settings.home / "reports")
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "taste":
        import json

        from .jobs import taste
        from .snapshots import latest

        print(json.dumps(taste.run(latest(settings.home / "snapshots"), settings.home), indent=2))
        return 0
    if args.command == "residual-lab":
        import json

        from .jobs import residual_lab
        from .snapshots import latest

        api = _api(settings)
        try:
            report = residual_lab.run(api, latest(settings.home / "snapshots"), settings.home)
        finally:
            api.close()
        print(json.dumps(report, indent=2))
        return 0
    if args.command == "scoreboard":
        import json

        from .jobs import scoreboard

        api = _api(settings)
        try:
            report = scoreboard.run(api, settings.home)
        finally:
            api.close()
        print(json.dumps(report["paired"], indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
