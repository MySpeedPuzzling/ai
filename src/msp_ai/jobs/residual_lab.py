"""Job `residual-lab`: can a small learned model correct the shown prediction model? (07 O1, 08, 09). Needs `train`.

Pulls the `predictions` export (every stored prediction next to its result), keeps one row per solo time - the
current model's own prediction (candidate v8 where it exists, else v7: what v8 shows) - and learns its **residual**
ln(actual) − ln(predicted) with gradient boosting (LightGBM, Huber loss) from facts known at prediction time:

- the prediction's own fields (difficulty used and its source, k indices, pace source, window width, prior, image
  estimate kind, live or reconstructed);
- the player's history strictly before the solve, from the snapshot's `solves` (counts, days since the last solve,
  solves in the last 7 / 30 days, earlier attempts on this puzzle, days since the last one, group solves);
- the puzzle (pieces, brand as a category, approval, EAN, artists) from `catalogue`;
- owning / wishing for the puzzle before the solve (`shelf`, `wishes`); unboxed, weekday.

Time split: fitted before `SPLIT`, early-stopped on the last `VALID_DAYS` before it, measured after it. The report says
MAE of ln time for v8 alone and v8 + correction, overall and per slice, and which features carry the correction -
aggregates only, to `<home>/reports/<snapshot>/residual-lab.json`. Nothing is sent to MSP: a winning feature becomes an
explicit term in the PHP model, proven there (`--ablation`).
"""

from __future__ import annotations

import bisect
import json
import logging
import math
import time
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from ..api import InternalApi
from ..snapshots import Snapshot

log = logging.getLogger(__name__)

SPLIT = "2026-09-01"
VALID_DAYS = 45
THREADS = 4
CURRENT = {7, 8}


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days


def load_predictions(api: InternalApi) -> dict[str, dict[str, Any]]:
    """timeId -> the current model's solo prediction (v8 over v7), only predictable ones with an actual time."""
    best: dict[str, dict[str, Any]] = {}
    seen = 0
    for r in api.stream_export("predictions"):
        seen += 1
        if (
            r["predictor"] != "candidate"
            or r["modelVersion"] not in CURRENT
            or r["kind"] != "solo"
            or not r["predictable"]
            or not r["predictedSeconds"]
            or not r["actualSeconds"]
            or r["actualSeconds"] < 60
        ):
            continue
        held = best.get(r["timeId"])
        if held is None or r["modelVersion"] > held["modelVersion"]:
            best[r["timeId"]] = r
    log.info("predictions export: %d rows read, %d solo times kept", seen, len(best))
    return best


class History:
    """Per-player solve history from the snapshot, for as-of features (strictly before a moment)."""

    def __init__(self, snapshot: Snapshot) -> None:
        self.all: dict[str, list[str]] = defaultdict(list)
        self.group: dict[str, list[str]] = defaultdict(list)
        self.on_puzzle: dict[tuple[str, str], list[str]] = defaultdict(list)
        for r in snapshot.records("solves"):
            at = r["solvedAt"]
            self.all[r["playerId"]].append(at)
            if r["kind"] != "solo":
                self.group[r["playerId"]].append(at)
            self.on_puzzle[(r["playerId"], r["puzzleId"])].append(at)
        for d in (self.all, self.group, self.on_puzzle):
            for v in d.values():
                v.sort()

    @staticmethod
    def _before(times: list[str], at: str) -> int:
        return bisect.bisect_left(times, at[:10])

    def features(self, player: str, puzzle: str, at: str) -> dict[str, float]:
        times = self.all.get(player, [])
        n = self._before(times, at)
        last = times[n - 1] if n else None
        week = n - self._before(times, (date.fromisoformat(at[:10]) - timedelta(days=7)).isoformat())
        month = n - self._before(times, (date.fromisoformat(at[:10]) - timedelta(days=30)).isoformat())
        own = self.on_puzzle.get((player, puzzle), [])
        k = self._before(own, at)
        return {
            "player_solves_before": math.log1p(n),
            "days_since_last_solve": math.log1p(_days(at, last)) if last else -1.0,
            "solves_last_7_days": float(week),
            "solves_last_30_days": float(month),
            "group_solves_before": math.log1p(self._before(self.group.get(player, []), at)),
            "attempts_on_puzzle_before": float(k),
            "days_since_last_attempt": math.log1p(_days(at, own[k - 1])) if k else -1.0,
        }


CATEGORICAL = ["difficultySource", "paceSource", "method", "imageKind", "source", "brand", "windowBucket"]


def build_rows(snapshot: Snapshot, predictions: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[float]]:
    catalogue = {r["id"]: r for r in snapshot.records("catalogue")}
    owned = {(r["playerId"], r["puzzleId"]): r["addedAt"] for r in snapshot.records("shelf")}
    wished = {(r["playerId"], r["puzzleId"]): r["addedAt"] for r in snapshot.records("wishes")}
    history = History(snapshot)
    rows, target = [], []
    for p in predictions.values():
        puzzle = catalogue.get(p["puzzleId"])
        if puzzle is None or not p["playerId"]:
            continue
        at = p["solvedAt"]
        lo50, hi50 = p["range50Low"], p["range50High"]
        lo80, hi80 = p["range80Low"], p["range80High"]
        key = (p["playerId"], p["puzzleId"])
        row: dict[str, Any] = {
            "_at": at,
            "_k": p["kIndices"],
            "_first": p["firstAttempt"],
            "ln_predicted": math.log(p["predictedSeconds"]),
            "window50": math.log(hi50 / lo50) if lo50 and hi50 else None,
            "window80": math.log(hi80 / lo80) if lo80 and hi80 else None,
            "k_indices": p["kIndices"],
            "difficulty_used": p["difficultyUsed"],
            "prior_log": p["priorLog"],
            "model_version": p["modelVersion"],
            "first_attempt": float(bool(p["firstAttempt"])),
            "unboxed": float(bool(p["unboxed"])),
            "weekday": float(date.fromisoformat(at[:10]).weekday()),
            "ln_pieces": math.log(puzzle["piecesCount"]) if puzzle["piecesCount"] else None,
            "approved": float(bool(puzzle["approved"])),
            "has_ean": float(bool(puzzle["hasEan"])),
            "artists": float(len(puzzle["artistIds"])),
            "owned_before": float(key in owned and owned[key] < at),
            "wished_before": float(key in wished and wished[key] < at),
            "difficultySource": p["difficultySource"],
            "paceSource": p["paceSource"],
            "method": p["method"],
            "imageKind": p["imageKind"],
            "source": p["source"],
            "brand": puzzle["brandId"],
            "windowBucket": p["windowBucket"],
            **history.features(p["playerId"], p["puzzleId"], at),
        }
        rows.append(row)
        target.append(math.log(p["actualSeconds"]) - row["ln_predicted"])
    return rows, target


def _frame(rows: list[dict[str, Any]]) -> Any:
    import numpy as np

    names = [k for k in rows[0] if not k.startswith("_")]
    codes: dict[str, dict[Any, int]] = {c: {} for c in CATEGORICAL}
    matrix = np.full((len(rows), len(names)), np.nan, dtype=np.float64)
    for i, row in enumerate(rows):
        for j, name in enumerate(names):
            v = row[name]
            if name in codes:
                v = codes[name].setdefault(v, len(codes[name])) if v is not None else None
            if v is not None:
                matrix[i, j] = float(v)
    return matrix, names


def _slice(row: dict[str, Any]) -> list[str]:
    k = row["_k"] or 0
    out = ["all", "first try" if row["_first"] else "repeat"]
    out.append("k=0" if k == 0 else "k 1-4" if k < 5 else "k 5-19" if k < 20 else "k 20+")
    return out


def run(api: InternalApi, snapshot: Snapshot, home: Path) -> dict[str, Any]:
    import lightgbm as lgb
    import numpy as np

    started = time.monotonic()
    predictions = load_predictions(api)
    rows, target = build_rows(snapshot, predictions)
    order = sorted(range(len(rows)), key=lambda i: rows[i]["_at"])
    rows = [rows[i] for i in order]
    y = np.array([target[i] for i in order])
    matrix, names = _frame(rows)
    valid_from = (date.fromisoformat(SPLIT) - timedelta(days=VALID_DAYS)).isoformat()
    at = np.array([r["_at"][:10] for r in rows])
    train, valid, test = at < valid_from, (at >= valid_from) & (at < SPLIT), at >= SPLIT
    cats = [names.index(c) for c in CATEGORICAL]
    params = {
        "objective": "huber",
        "alpha": 0.15,
        "learning_rate": 0.03,
        "num_leaves": 31,
        "min_data_in_leaf": 200,
        "feature_fraction": 0.8,
        "bagging_fraction": 0.8,
        "bagging_freq": 1,
        "lambda_l2": 1.0,
        "cat_smooth": 50,
        "min_data_per_group": 200,
        "num_threads": THREADS,
        "verbose": -1,
        "seed": 7,
    }
    model = lgb.train(
        params,
        lgb.Dataset(matrix[train], y[train], feature_name=names, categorical_feature=cats),
        num_boost_round=2000,
        valid_sets=[lgb.Dataset(matrix[valid], y[valid], feature_name=names, categorical_feature=cats)],
        callbacks=[lgb.early_stopping(100, verbose=False)],
    )
    correction = model.predict(matrix[test], num_iteration=model.best_iteration)
    test_rows = [r for r, t in zip(rows, test, strict=True) if t]
    base_err = np.abs(y[test])
    new_err = np.abs(y[test] - correction)
    slices: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[int]] = defaultdict(list)
    for i, r in enumerate(test_rows):
        for s in _slice(r):
            groups[s].append(i)
    for s, idx in sorted(groups.items()):
        ix = np.array(idx)
        slices[s] = {
            "n": len(idx),
            "maeModel": round(float(base_err[ix].mean()), 4),
            "maeWithCorrection": round(float(new_err[ix].mean()), 4),
            "biasModel": round(float(y[test][ix].mean()), 4),
        }
    gain = model.feature_importance(importance_type="gain")
    total = float(gain.sum()) or 1.0
    importance = sorted(
        ((n, round(float(g) / total, 4)) for n, g in zip(names, gain, strict=True)), key=lambda x: -x[1]
    )
    report = {
        "snapshot": snapshot.name,
        "split": SPLIT,
        "rows": {"train": int(train.sum()), "valid": int(valid.sum()), "test": int(test.sum())},
        "bestIteration": model.best_iteration,
        "slices": slices,
        "featureImportanceGain": dict(importance[:25]),
        "seconds": round(time.monotonic() - started, 1),
    }
    folder = home / "reports" / snapshot.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "residual-lab.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
