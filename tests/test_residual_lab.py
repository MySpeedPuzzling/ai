import gzip
import json
import math
import random

import httpx
import pytest

pytest.importorskip("lightgbm")

from msp_ai.api import InternalApi  # noqa: E402
from msp_ai.jobs import residual_lab  # noqa: E402
from msp_ai.snapshots import latest  # noqa: E402


def _write(folder, name, records):
    with gzip.open(folder / f"{name}.ndjson.gz", "wt") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def test_learns_a_bias_the_model_misses(tmp_path, monkeypatch):
    """Unboxed solves are 20 % slower than predicted in the synthetic data: the correction must find it."""
    rng = random.Random(3)  # noqa: S311 - synthetic test data
    folder = tmp_path / "snapshots" / "2026-12-12"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"createdAt": "2026-12-12T06:00:00Z", "exports": {}}))
    preds, solves = [], []
    for i in range(6000):
        day = f"2026-{1 + i % 11:02d}-{1 + i % 27:02d}T00:00:00Z"
        unboxed = i % 4 == 0
        predicted = 3600.0
        actual = predicted * math.exp((0.2 if unboxed else 0.0) + rng.gauss(0, 0.05))
        player, puzzle = f"p{i % 300}", f"z{i % 500}"
        solves.append({"playerId": player, "puzzleId": puzzle, "solvedAt": day, "kind": "solo"})
        preds.append(
            {
                "id": f"r{i}",
                "timeId": f"t{i}",
                "puzzleId": puzzle,
                "playerId": player,
                "kind": "solo",
                "predictor": "candidate",
                "modelVersion": 7,
                "source": "reconstructed",
                "predictable": True,
                "method": "m",
                "predictedSeconds": predicted,
                "range50Low": 3000,
                "range50High": 4300,
                "range80Low": 2500,
                "range80High": 5200,
                "difficultyUsed": 1.0,
                "difficultySource": "posterior",
                "kIndices": 10,
                "paceSource": "own",
                "priorLog": 0.0,
                "windowBucket": "b",
                "imageKind": None,
                "actualSeconds": actual,
                "solvedAt": day,
                "firstAttempt": True,
                "unboxed": unboxed,
            }
        )
    _write(folder, "solves", solves)
    _write(
        folder,
        "catalogue",
        [
            {"id": f"z{j}", "piecesCount": 1000, "brandId": "b1", "approved": True, "hasEan": True, "artistIds": []}
            for j in range(500)
        ],
    )
    _write(folder, "shelf", [])
    _write(folder, "wishes", [])
    body = "".join(json.dumps(p) + "\n" for p in preds)
    api = InternalApi(
        "http://web",
        token=lambda: "t",
        sleep=lambda _s: None,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=body)),
    )
    monkeypatch.setattr(residual_lab, "SPLIT", "2026-09-01")

    report = residual_lab.run(api, latest(tmp_path / "snapshots"), tmp_path)

    overall = report["slices"]["all"]
    assert overall["maeWithCorrection"] < overall["maeModel"] * 0.6
    assert next(iter(report["featureImportanceGain"])) == "unboxed"
