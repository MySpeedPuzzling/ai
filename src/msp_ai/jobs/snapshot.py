"""Job `snapshot`: pull every export into a dated, compressed snapshot on the artifacts volume (roadmap A5 + A6).

Models train on a stable copy, never on a stream that changes under them, and a past snapshot lets a model be measured
on what it could have known then. Layout under `<home>/snapshots/`:

    2026-12-12/solves.ndjson.gz     one export, NDJSON as MSP sent it, gzip
    2026-12-12/manifest.json        counts, seconds, bytes, sha256 and the quality report of every export

A snapshot is all or nothing: it is written into `<date>.partial/` and renamed only when every export arrived whole and
passed the checks; a failed run leaves nothing behind but its log. The data never leaves the volume (D3: nothing derived
from players' data in git, nothing printed - the job logs counts only).

Checks (A6), against the previous snapshot's manifest:
- **Count drop** of more than `MAX_DROP` fails the run (MSP's data only grows; a big drop is a broken query or stream).
- **Schema**: a field that every record carried last time and is now missing fails; new fields are logged.
- **Null rate** of a field rising by more than `NULL_JUMP` (absolute) is logged as a warning, not a failure.
- **Freshness**: the newest timestamp of exports that grow every day (`FRESH_WITHIN`) older than its limit fails.

Retention: the newest `KEEP_DAILY` snapshots plus the first snapshot of each of the last `KEEP_MONTHLY` months.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import logging
import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from ..api import InternalApi

log = logging.getLogger(__name__)

EXPORTS = (
    "solves",
    "shelf",
    "wishes",
    "lends",
    "searches",
    "market",
    "catalogue",
    "decisions",
    "notifications",
    "pushes",
)
MAX_DROP = 0.2
NULL_JUMP = 0.2
KEEP_DAILY = 14
KEEP_MONTHLY = 12
MIN_FREE_BYTES = 5 * 1024**3
# Exports that grow every day, and the field whose newest value must be recent
FRESH_WITHIN: dict[str, tuple[str, timedelta]] = {
    "solves": ("solvedAt", timedelta(days=2)),
}
# Fields read as timestamps for the freshness check and the report (ISO-8601 UTC, `…Z`)
TIMESTAMP_SUFFIX = "At"


class SnapshotFailed(RuntimeError):
    pass


@dataclass
class FieldStats:
    present: int = 0
    nulls: int = 0


@dataclass
class ExportReport:
    name: str
    records: int = 0
    seconds: float = 0.0
    bytes: int = 0
    sha256: str = ""
    fields: dict[str, dict[str, float]] = field(default_factory=dict)
    newest: dict[str, str] = field(default_factory=dict)


def _write_export(api: InternalApi, name: str, target: Path) -> ExportReport:
    started = time.monotonic()
    stats: dict[str, FieldStats] = {}
    newest: dict[str, str] = {}
    records = 0
    with gzip.open(target, "wt", encoding="utf-8", compresslevel=6) as out:
        for record in api.stream_export(name):
            records += 1
            out.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")))
            out.write("\n")
            for key, value in record.items():
                s = stats.setdefault(key, FieldStats())
                s.present += 1
                if value is None:
                    s.nulls += 1
                elif key.endswith(TIMESTAMP_SUFFIX) and isinstance(value, str) and value > newest.get(key, ""):
                    newest[key] = value

    digest = hashlib.sha256()
    with target.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            digest.update(chunk)

    return ExportReport(
        name=name,
        records=records,
        seconds=round(time.monotonic() - started, 1),
        bytes=target.stat().st_size,
        sha256=digest.hexdigest(),
        fields={
            key: {
                "presence": round(s.present / records, 4) if records else 0.0,
                "nullRate": round(s.nulls / s.present, 4) if s.present else 0.0,
            }
            for key, s in sorted(stats.items())
        },
        newest=newest,
    )


def check(report: ExportReport, previous: dict[str, Any] | None, now: datetime) -> tuple[list[str], list[str]]:
    """Returns (problems that fail the run, warnings that are only logged)."""
    problems: list[str] = []
    warnings: list[str] = []
    name = report.name

    if name in FRESH_WITHIN and report.records:
        key, limit = FRESH_WITHIN[name]
        latest = report.newest.get(key)
        if latest is None:
            problems.append(f"{name}: no {key} in any record")
        elif now - datetime.fromisoformat(latest.replace("Z", "+00:00")) > limit:
            problems.append(f"{name}: newest {key} is {latest}, older than {limit.days} days")

    if not previous:
        return problems, warnings

    before = previous.get("records", 0)
    if before and report.records < before * (1 - MAX_DROP):
        problems.append(f"{name}: {report.records} records, {before} last time")

    before_fields: dict[str, dict[str, float]] = previous.get("fields", {})
    for key, stats in before_fields.items():
        if stats.get("presence", 0) >= 1.0 and report.records and report.fields.get(key, {}).get("presence", 0) < 1.0:
            problems.append(f"{name}: field {key!r} was in every record, now missing from some")
        if key in report.fields:
            jump = report.fields[key]["nullRate"] - stats.get("nullRate", 0.0)
            if jump > NULL_JUMP:
                warnings.append(
                    f"{name}: {key!r} null rate {stats.get('nullRate', 0):.0%} -> {report.fields[key]['nullRate']:.0%}"
                )
    for key in report.fields.keys() - before_fields.keys():
        warnings.append(f"{name}: new field {key!r}")

    return problems, warnings


def _snapshots(root: Path) -> list[Path]:
    """Finished snapshots, oldest first."""
    found = []
    for path in root.iterdir() if root.exists() else []:
        if not path.is_dir() or not (path / "manifest.json").exists():
            continue
        try:
            date.fromisoformat(path.name)
        except ValueError:
            continue
        found.append(path)
    return sorted(found, key=lambda p: p.name)


def to_keep(names: list[str], keep_daily: int = KEEP_DAILY, keep_monthly: int = KEEP_MONTHLY) -> set[str]:
    """Snapshot names (ISO dates) to keep: the newest `keep_daily`, and the first of each of the newest months."""
    ordered = sorted(names)
    keep = set(ordered[-keep_daily:]) if keep_daily else set()
    first_of_month: dict[str, str] = {}
    for name in ordered:
        first_of_month.setdefault(name[:7], name)
    for month in sorted(first_of_month)[-keep_monthly:] if keep_monthly else []:
        keep.add(first_of_month[month])
    return keep


def prune(root: Path) -> list[str]:
    snapshots = _snapshots(root)
    keep = to_keep([p.name for p in snapshots], KEEP_DAILY, KEEP_MONTHLY)
    removed = []
    for path in snapshots:
        if path.name not in keep:
            shutil.rmtree(path)
            removed.append(path.name)
    for leftover in root.glob("*.partial"):
        shutil.rmtree(leftover, ignore_errors=True)
    # Reports and shadow outputs are named after their snapshot and follow its retention
    for sibling in ("reports", "shadow"):
        folder = root.parent / sibling
        for path in folder.iterdir() if folder.exists() else []:
            if path.is_dir() and path.name not in keep and _is_date(path.name):
                shutil.rmtree(path)
    return removed


def _is_date(name: str) -> bool:
    try:
        date.fromisoformat(name)
    except ValueError:
        return False
    return True


def run(
    api: InternalApi,
    root: Path,
    exports: tuple[str, ...] = EXPORTS,
    now: datetime | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    root.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(root).free < MIN_FREE_BYTES:
        raise SnapshotFailed(f"less than {MIN_FREE_BYTES // 1024**3} GB free on {root}")

    name = now.date().isoformat()
    final = root / name
    partial = root / f"{name}.partial"
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir()

    finished = _snapshots(root)
    previous_dir = next((p for p in reversed(finished) if p.name != name), None)
    previous: dict[str, Any] = (
        json.loads((previous_dir / "manifest.json").read_text())["exports"] if previous_dir else {}
    )

    try:
        reports = []
        problems: list[str] = []
        for export in exports:
            report = _write_export(api, export, partial / f"{export}.ndjson.gz")
            log.info(
                "export %s: %d records, %.1f MB, %.1f s", export, report.records, report.bytes / 1e6, report.seconds
            )
            failing, warnings = check(report, previous.get(export), now)
            for warning in warnings:
                log.warning("%s", warning)
            problems.extend(failing)
            reports.append(report)
        if problems:
            raise SnapshotFailed("; ".join(problems))

        manifest = {
            "createdAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "previous": previous_dir.name if previous_dir else None,
            "exports": {r.name: asdict(r) for r in reports},
        }
        (partial / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        if final.exists():
            shutil.rmtree(final)
        partial.rename(final)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise

    removed = prune(root)
    if removed:
        log.info("removed old snapshots: %s", ", ".join(removed))
    return manifest
