"""Job `taste`: taste model v0 in shadow mode (roadmap D1, tracker AI-40). Needs the `train` extra.

Implicit feedback only: a player "touched" a puzzle when they own it, wished for it, solved it or borrowed it (one
binary signal per player-puzzle pair - v0 does not weigh the kinds). Candidates, scored for every unseen puzzle:

- `popularity_last_30_days` - the C1 baseline (players who touched the puzzle in the 30 days before the cutoff);
- `als` - matrix factorisation (`implicit`, 64 factors, alpha 20);
- `als_plus_recent` - ALS and recent popularity, each standardised per player, summed with weight `RECENT_WEIGHT`.
  What players take up next is strongly what is new and trending; ALS alone barely beats that, the blend does
  (journal 2026-12-12: recall@20 0.100 vs 0.071).

Each candidate is fitted on the C1 split's known part and measured on the held-out puzzles exactly like the baselines
(baselines.evaluate), so the numbers compare one to one. Settings were chosen on the split of 2026-12-12; a later
snapshot's held-out months are fresh data for them.

Shadow output: the best candidate is refitted on everything (recent popularity = the last 30 days before the snapshot)
and its top `SHADOW_N` for every player with at least `baselines.MIN_KNOWN` puzzles go to
`<home>/shadow/<snapshot>/taste.ndjson.gz` - on the volume only, shown nowhere, sent nowhere (D6). The report
(aggregates) goes to `<home>/reports/<snapshot>/taste.json`.
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from ..snapshots import Snapshot
from . import baselines

log = logging.getLogger(__name__)

SHADOW_N = 50
THREADS = 4  # the jobs container has 4 CPUs (lily.srv apps/msp-ai/compose.yaml)
MODEL_VERSION = "taste-v0"
RECENT_WEIGHT = 1.0
BATCH = 1000


class Matrix:
    """Players x puzzles, binary, as a CSR matrix with the id maps."""

    def __init__(self, pairs: dict[str, set[str]]) -> None:
        import numpy as np
        from scipy.sparse import csr_matrix

        self.players = sorted(pairs)
        self.puzzles = sorted({p for items in pairs.values() for p in items})
        self.player_index = {p: i for i, p in enumerate(self.players)}
        self.puzzle_index = {p: i for i, p in enumerate(self.puzzles)}
        rows, cols = [], []
        for player, items in pairs.items():
            r = self.player_index[player]
            for item in items:
                rows.append(r)
                cols.append(self.puzzle_index[item])
        data = np.ones(len(rows), dtype=np.float32)
        self.csr = csr_matrix((data, (rows, cols)), shape=(len(self.players), len(self.puzzles))).tocsr()

    def popularity(self, counts: Counter[str]) -> Any:
        import numpy as np

        vector = np.zeros(len(self.puzzles), dtype=np.float32)
        for puzzle, count in counts.items():
            if puzzle in self.puzzle_index:
                vector[self.puzzle_index[puzzle]] = count
        return np.log1p(vector)


def _standardised(scores: Any) -> Any:
    return (scores - scores.mean(axis=1, keepdims=True)) / (scores.std(axis=1, keepdims=True) + 1e-9)


def _scorers(matrix: Matrix, recent: Any) -> dict[str, Callable[[Any], Any]]:
    """name -> scores(player rows) for every puzzle; ALS is fitted here."""
    import numpy as np
    from implicit.als import AlternatingLeastSquares

    als = AlternatingLeastSquares(
        factors=64, regularization=0.05, alpha=20.0, iterations=20, num_threads=THREADS, random_state=7
    )
    als.fit(matrix.csr, show_progress=False)
    users, items = np.asarray(als.user_factors), np.asarray(als.item_factors)

    def popularity(rows: Any) -> Any:
        return np.tile(recent, (len(rows), 1))

    def factors(rows: Any) -> Any:
        return (users[rows] @ items.T).astype(np.float32)

    def blend(rows: Any) -> Any:
        return _standardised(factors(rows)) + RECENT_WEIGHT * _standardised(popularity(rows))

    return {"popularity_last_30_days": popularity, "als": factors, "als_plus_recent": blend}


def _top(matrix: Matrix, players: list[str], score: Callable[[Any], Any], n: int) -> dict[str, list[str]]:
    """The best `n` puzzles each player has not touched yet."""
    import numpy as np

    out: dict[str, list[str]] = {}
    for start in range(0, len(players), BATCH):
        chunk = players[start : start + BATCH]
        rows = np.array([matrix.player_index[p] for p in chunk])
        scores = score(rows)
        seen = matrix.csr[rows]
        for r in range(len(chunk)):
            scores[r, seen[r].indices] = -np.inf
        k = min(n, scores.shape[1] - 1)
        best = np.argpartition(-scores, k, axis=1)[:, :k]
        for r, player in enumerate(chunk):
            ordered = best[r][np.argsort(-scores[r, best[r]])]
            out[player] = [matrix.puzzles[i] for i in ordered if np.isfinite(scores[r, i])]
    return out


def run(snapshot: Snapshot, home: Path) -> dict[str, Any]:
    from threadpoolctl import threadpool_limits

    split = baselines.taste_split(snapshot)
    known = {p: {i for i, at in v.items() if at <= split.cutoff} for p, v in split.first.items()}
    known_matrix = Matrix({p: s for p, s in known.items() if s})
    test_players = [p for p in split.test if p in known_matrix.player_index]
    recall = f"recall@{baselines.K}"

    results: dict[str, Any] = {}
    with threadpool_limits(limits=THREADS):
        started = time.monotonic()
        scorers = _scorers(known_matrix, known_matrix.popularity(split.recent))
        for name, score in scorers.items():
            picks = _top(known_matrix, test_players, score, baselines.K)
            results[name] = baselines.evaluate(split, lambda p, _known, r=picks: r.get(p, []))
            log.info("taste %s: %s", name, results[name])
        fit_seconds = round(time.monotonic() - started, 1)

        best = max(results, key=lambda n: results[n][recall])
        baseline = results["popularity_last_30_days"][recall]

        everything = {p: set(v) for p, v in split.first.items() if len(v) >= baselines.MIN_KNOWN}
        full = Matrix(everything)
        last_30 = baselines._iso(snapshot.created_at - timedelta(days=30))
        recent_now: Counter[str] = Counter(
            puzzle for puzzles in split.first.values() for puzzle, at in puzzles.items() if at > last_30
        )
        shadow = _top(full, full.players, _scorers(full, full.popularity(recent_now))[best], SHADOW_N)

    shadow_folder = home / "shadow" / snapshot.name
    shadow_folder.mkdir(parents=True, exist_ok=True)
    with gzip.open(shadow_folder / "taste.ndjson.gz", "wt", encoding="utf-8") as f:
        for player, puzzles in shadow.items():
            f.write(json.dumps({"playerId": player, "puzzleIds": puzzles, "model": f"{MODEL_VERSION}:{best}"}) + "\n")

    report = {
        "snapshot": snapshot.name,
        "model": MODEL_VERSION,
        "cutoff": split.cutoff,
        "testPlayers": len(split.test),
        "results": results,
        "fitAndScoreSeconds": fit_seconds,
        "best": best,
        "beatsBaseline": results[best][recall] > baseline,
        "liftOverBaseline": round(results[best][recall] / baseline, 2) if baseline else None,
        "shadowPlayers": len(shadow),
    }
    folder = home / "reports" / snapshot.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "taste.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
