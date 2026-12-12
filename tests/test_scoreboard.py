import json
from datetime import UTC, datetime

import httpx

from msp_ai.api import InternalApi
from msp_ai.jobs import scoreboard


def _row(time_id, version, predicted, actual, *, first=False, source="live", kind="solo"):
    return {
        "id": f"{time_id}-{version}",
        "timeId": time_id,
        "puzzleId": "z",
        "playerId": "p",
        "kind": kind,
        "predictor": "candidate",
        "modelVersion": version,
        "source": source,
        "predictable": True,
        "method": "m",
        "shown": version == 8,
        "predictedSeconds": predicted,
        "range50Low": predicted * 0.9,
        "range50High": predicted * 1.1,
        "range80Low": predicted * 0.8,
        "range80High": predicted * 1.25,
        "actualSeconds": actual,
        "solvedAt": "2026-12-10T00:00:00Z",
        "firstAttempt": first,
        "unboxed": False,
    }


def test_paired_comparison_uses_only_results_both_models_predicted(tmp_path):
    rows = [
        _row("t1", 8, 3600, 3960),
        _row("t1", 9, 3900, 3960),  # v9 closer
        _row("t2", 8, 3600, 3600),
        _row("t2", 9, 3600, 3600),
        _row("t3", 8, 1000, 3000),  # only v8: not in the paired table
    ]
    body = "".join(json.dumps(r) + "\n" for r in rows)
    api = InternalApi(
        "http://web",
        token=lambda: "t",
        sleep=lambda _s: None,
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=body)),
    )

    report = scoreboard.run(api, tmp_path, now=datetime(2026, 12, 12, tzinfo=UTC))

    pair = report["paired"]["7d"]["candidate v8 vs candidate v9"]
    assert pair["n"] == 2
    assert pair["maeB"] < pair["maeA"]
    v8 = report["models"]["7d"]["live"]["candidate v8"]["solo / repeat"]
    assert v8["n"] == 3 and v8["hit80"] is not None
    assert (tmp_path / "reports" / "2026-12-12" / "scoreboard.json").exists()
