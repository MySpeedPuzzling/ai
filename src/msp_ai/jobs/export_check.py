"""Job `export-check`: pull every export, count its records, compare with the previous run.

The first job on lily (roadmap P3): it proves the whole path - private network, scoped token, forwarded headers,
NDJSON streaming - and keeps checking it nightly. It stores nothing but the counts; the records are discarded as they
stream. It prints counts and seconds only, never a record.

A count that falls by more than `MAX_DROP` against the previous run fails the job: MSP's data only grows (deletions are
rare and small), so a big drop means a cut-off stream or a broken query, not reality (architecture.md "Exports").
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from ..api import InternalApi

log = logging.getLogger(__name__)

EXPORTS = ("solves", "shelf", "wishes", "lends")
MAX_DROP = 0.2


@dataclass(frozen=True)
class ExportCount:
    name: str
    records: int
    seconds: float


class ExportCountDropped(RuntimeError):
    pass


def count_export(api: InternalApi, name: str) -> ExportCount:
    started = time.monotonic()
    records = sum(1 for _ in api.stream_export(name))
    return ExportCount(name=name, records=records, seconds=round(time.monotonic() - started, 1))


def check_against_previous(counts: list[ExportCount], previous: dict[str, int]) -> list[str]:
    problems = []
    for count in counts:
        before = previous.get(count.name)
        if before and count.records < before * (1 - MAX_DROP):
            problems.append(f"{count.name}: {count.records} records, {before} last run")
    return problems


def run(api: InternalApi, state_file: Path, exports: tuple[str, ...] = EXPORTS) -> list[ExportCount]:
    previous: dict[str, int] = json.loads(state_file.read_text()) if state_file.exists() else {}
    counts = []
    for name in exports:
        count = count_export(api, name)
        log.info("export %s: %d records in %.1f s", count.name, count.records, count.seconds)
        counts.append(count)

    problems = check_against_previous(counts, previous)
    if problems:
        raise ExportCountDropped("record counts fell by more than 20 %: " + "; ".join(problems))

    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text(json.dumps({c.name: c.records for c in counts}, indent=2) + "\n")
    return counts
