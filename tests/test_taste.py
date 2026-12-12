import gzip
import json

import pytest

pytest.importorskip("implicit")

from msp_ai.jobs import taste  # noqa: E402
from msp_ai.snapshots import latest  # noqa: E402


def _write(folder, name, records):
    with gzip.open(folder / f"{name}.ndjson.gz", "wt") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def test_taste_fits_measures_and_writes_shadow_picks(tmp_path):
    folder = tmp_path / "snapshots" / "2026-12-12"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"createdAt": "2026-12-12T06:00:00Z", "exports": {}}))
    old, new = "2026-08-01T00:00:00Z", "2026-11-20T00:00:00Z"
    solves = []
    # Two taste groups: players 0-29 like a*, players 30-59 like b*. Each later touches one more of their group.
    for i in range(60):
        group = "a" if i < 30 else "b"
        for j in range(5):
            if (i + j) % 6 != 0:
                solves.append({"playerId": f"p{i}", "puzzleId": f"{group}{j}", "solvedAt": old})
        solves.append({"playerId": f"p{i}", "puzzleId": f"{group}{(i % 6) - 1 if i % 6 else 5}", "solvedAt": new})
    _write(folder, "solves", solves)
    for name in ("shelf", "wishes", "lends"):
        _write(folder, name, [])

    report = taste.run(latest(tmp_path / "snapshots"), tmp_path)

    assert report["testPlayers"] > 0
    assert set(report["results"]) == {"popularity_last_30_days", "als", "als_plus_recent"}
    assert report["results"][report["best"]]["recall@20"] >= 0
    with gzip.open(tmp_path / "shadow" / "2026-12-12" / "taste.ndjson.gz", "rt") as f:
        picks = [json.loads(line) for line in f]
    assert len(picks) == report["shadowPlayers"] == 60
    touched: dict[str, set[str]] = {}
    for r in solves:
        touched.setdefault(r["playerId"], set()).add(r["puzzleId"])
    for pick in picks:
        assert pick["puzzleIds"], pick["playerId"]
        assert not touched[pick["playerId"]] & set(pick["puzzleIds"])  # never something already touched
    assert (tmp_path / "reports" / "2026-12-12" / "taste.json").exists()
