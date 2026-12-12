"""Reading the snapshots the `snapshot` job writes (`<home>/snapshots/<date>/<export>.ndjson.gz`, architecture.md)."""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any


class NoSnapshot(RuntimeError):
    pass


class Snapshot:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.name = folder.name
        self.day = date.fromisoformat(folder.name)
        self.manifest: dict[str, Any] = json.loads((folder / "manifest.json").read_text())

    @property
    def created_at(self) -> datetime:
        return datetime.fromisoformat(self.manifest["createdAt"].replace("Z", "+00:00"))

    def has(self, export: str) -> bool:
        return (self.folder / f"{export}.ndjson.gz").exists()

    def records(self, export: str) -> Iterator[dict[str, Any]]:
        path = self.folder / f"{export}.ndjson.gz"
        if not path.exists():
            raise NoSnapshot(f"snapshot {self.name} has no export {export!r}")
        with gzip.open(path, "rt", encoding="utf-8") as f:
            for line in f:
                yield json.loads(line)


def latest(root: Path) -> Snapshot:
    """The newest finished snapshot (a folder named by date with a manifest)."""
    found = []
    for path in root.iterdir() if root.exists() else []:
        try:
            date.fromisoformat(path.name)
        except ValueError:
            continue
        if (path / "manifest.json").exists():
            found.append(path)
    if not found:
        raise NoSnapshot(f"no snapshot in {root}")
    return Snapshot(max(found, key=lambda p: p.name))


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
