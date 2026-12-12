"""Job `scoreboard`: how precise is each prediction model on real results - live comparison (Jan: v8 vs v9 vs …).

Reads the `predictions` export (every stored prediction next to its result) and scores every (predictor, model
version) on the results of the last `WINDOWS` days: MAE of ln time, bias (mean ln actual − ln predicted; > 0 = slower
than predicted), how often the 50 % and 80 % windows held, per kind (solo / pair / team) and attempt (first try /
repeat). A **paired** table compares two models only on the results both predicted (v8 vs v9 on the same repeats) -
the fair comparison. `live` rows (made before the solve) are scored separately from `reconstructed` ones (rebuilt
later from data before the solve): live is the truth players saw, reconstructed has far more rows.

Aggregates only, to `<home>/reports/<snapshot or today>/scoreboard.json`; nothing goes back to MSP.
"""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..api import InternalApi

log = logging.getLogger(__name__)

WINDOWS = (7, 30, 90)
PAIRS = (("candidate", 8, "candidate", 9), ("candidate", 7, "candidate", 8))


class Score:
    __slots__ = ("n", "abs_sum", "sum", "hit50", "hit80", "windows")

    def __init__(self) -> None:
        self.n = 0
        self.abs_sum = 0.0
        self.sum = 0.0
        self.hit50 = 0
        self.hit80 = 0
        self.windows = 0

    def add(self, r: dict[str, Any]) -> float:
        err = math.log(r["actualSeconds"]) - math.log(r["predictedSeconds"])
        self.n += 1
        self.abs_sum += abs(err)
        self.sum += err
        if r["range50Low"] and r["range50High"] and r["range80Low"] and r["range80High"]:
            self.windows += 1
            self.hit50 += r["range50Low"] <= r["actualSeconds"] <= r["range50High"]
            self.hit80 += r["range80Low"] <= r["actualSeconds"] <= r["range80High"]
        return err

    def out(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "mae": round(self.abs_sum / self.n, 4) if self.n else None,
            "bias": round(self.sum / self.n, 4) if self.n else None,
            "hit50": round(self.hit50 / self.windows, 3) if self.windows else None,
            "hit80": round(self.hit80 / self.windows, 3) if self.windows else None,
        }


def _usable(r: dict[str, Any]) -> bool:
    return bool(
        r["predictable"] is not False and r["predictedSeconds"] and r["actualSeconds"] and r["actualSeconds"] >= 60
    )


def run(api: InternalApi, home: Path, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    starts = {w: (now - timedelta(days=w)).strftime("%Y-%m-%dT%H:%M:%SZ") for w in WINDOWS}
    scores: dict[tuple, Score] = defaultdict(Score)
    by_time: dict[int, dict[str, dict[tuple, float]]] = {w: defaultdict(dict) for w in WINDOWS}
    for r in api.stream_export("predictions"):
        if not _usable(r):
            continue
        model = (r["predictor"], r["modelVersion"])
        attempt = "first try" if r["firstAttempt"] else "repeat"
        for w, start in starts.items():
            if r["solvedAt"] < start:
                continue
            for source in (r["source"], "all"):
                for slice_ in ((r["kind"], attempt), (r["kind"], "all")):
                    err = scores[(w, source, model, *slice_)].add(r)
            if r["kind"] == "solo":
                by_time[w][r["timeId"]][(*model, r["source"])] = err

    table: dict[str, Any] = {}
    for (w, source, (predictor, version), kind, attempt), score in sorted(scores.items(), key=lambda kv: str(kv[0])):
        table.setdefault(f"{w}d", {}).setdefault(source, {}).setdefault(f"{predictor} v{version}", {})[
            f"{kind} / {attempt}"
        ] = score.out()

    paired: dict[str, Any] = {}
    for w in WINDOWS:
        for pa, va, pb, vb in PAIRS:
            a_abs = b_abs = 0.0
            n = 0
            for preds in by_time[w].values():
                a = next((e for (p, v, _s), e in preds.items() if p == pa and v == va), None)
                b = next((e for (p, v, _s), e in preds.items() if p == pb and v == vb), None)
                if a is not None and b is not None:
                    n += 1
                    a_abs += abs(a)
                    b_abs += abs(b)
            if n:
                paired.setdefault(f"{w}d", {})[f"{pa} v{va} vs {pb} v{vb}"] = {
                    "n": n,
                    "maeA": round(a_abs / n, 4),
                    "maeB": round(b_abs / n, 4),
                    "change": f"{100 * (b_abs / a_abs - 1):+.1f} %" if a_abs else None,
                }

    report = {
        "computedAt": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windowsDays": list(WINDOWS),
        "paired": paired,
        "models": table,
    }
    folder = home / "reports" / now.date().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "scoreboard.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
