"""Job `taste`: taste model v0 in shadow mode (roadmap D1, tracker AI-40). Needs the `train` extra.

Implicit feedback only: a player "touched" a puzzle when they own it, wished for it, solved it or borrowed it (one
binary signal each player-puzzle pair - v0 does not weigh the kinds). Candidates, all from the `implicit` library:
item-kNN (cosine, BM25) and ALS matrix factorisation. Each is fitted on the C1 split's known part and measured on the
held-out puzzles exactly like the popularity baselines (baselines.evaluate), so the numbers compare one to one.

Shadow output: the model with the best recall@K is refitted on everything and its top `SHADOW_N` puzzles for every
player with at least `baselines.MIN_KNOWN` known puzzles go to `<home>/shadow/<snapshot>/taste.ndjson.gz` - on the
volume only, shown nowhere, sent nowhere (D6: nothing reaches players before it beats its baseline and Jan says so).
The report (aggregates) goes to `<home>/reports/<snapshot>/taste.json`.
"""

from __future__ import annotations

import gzip
import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..snapshots import Snapshot
from . import baselines

log = logging.getLogger(__name__)

SHADOW_N = 50
THREADS = 4  # the jobs container has 4 CPUs (lily.srv apps/msp-ai/compose.yaml)
MODEL_VERSION = "taste-v0"


def _models() -> dict[str, Callable[[], Any]]:
    from implicit.als import AlternatingLeastSquares
    from implicit.nearest_neighbours import BM25Recommender, CosineRecommender

    return {
        "itemknn_cosine": lambda: CosineRecommender(K=100, num_threads=THREADS),
        "itemknn_bm25": lambda: BM25Recommender(K=100, K1=1.2, B=0.75, num_threads=THREADS),
        "als_64": lambda: AlternatingLeastSquares(
            factors=64, regularization=0.05, alpha=20.0, iterations=20, num_threads=THREADS, random_state=7
        ),
    }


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


def _recommend_all(model: Any, matrix: Matrix, players: list[str], n: int) -> dict[str, list[str]]:
    import numpy as np

    out: dict[str, list[str]] = {}
    batch = 2000
    for start in range(0, len(players), batch):
        chunk = players[start : start + batch]
        ids = np.array([matrix.player_index[p] for p in chunk])
        items, _scores = model.recommend(ids, matrix.csr[ids].tocsr(), N=n, filter_already_liked_items=True)
        for player, row in zip(chunk, items, strict=True):
            out[player] = [matrix.puzzles[i] for i in row if i >= 0]
    return out


def run(snapshot: Snapshot, home: Path) -> dict[str, Any]:
    from threadpoolctl import threadpool_limits

    split = baselines.taste_split(snapshot)
    known_matrix = Matrix(
        {
            p: items
            for p, items in ((p, {i for i, at in v.items() if at <= split.cutoff}) for p, v in split.first.items())
            if items
        }
    )
    popularity = baselines._ranking(dict(split.recent))
    results: dict[str, Any] = {
        "popularity_last_30_days": baselines.evaluate(
            split, lambda _p, known: baselines._top_unseen(popularity, known, baselines.K)
        )
    }
    timings: dict[str, float] = {}
    test_players = [p for p in split.test if p in known_matrix.player_index]
    with threadpool_limits(limits=THREADS):
        for name, make in _models().items():
            started = time.monotonic()
            model = make()
            model.fit(known_matrix.csr, show_progress=False)
            recs = _recommend_all(model, known_matrix, test_players, baselines.K)
            results[name] = baselines.evaluate(split, lambda p, _known, r=recs: r.get(p, []))
            timings[name] = round(time.monotonic() - started, 1)
            log.info("taste %s: %s in %.1f s", name, results[name], timings[name])

        recall = f"recall@{baselines.K}"
        best = max((n for n in results if n != "popularity_last_30_days"), key=lambda n: results[n][recall])
        beats = results[best][recall] > results["popularity_last_30_days"][recall]

        everything = {p: set(v) for p, v in split.first.items() if len(v) >= baselines.MIN_KNOWN}
        full = Matrix(everything)
        model = _models()[best]()
        model.fit(full.csr, show_progress=False)
        shadow = _recommend_all(model, full, full.players, SHADOW_N)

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
        "secondsPerModel": timings,
        "best": best,
        "beatsBaseline": beats,
        "liftOverBaseline": round(results[best][recall] / results["popularity_last_30_days"][recall], 2)
        if results["popularity_last_30_days"][recall]
        else None,
        "shadowPlayers": len(shadow),
    }
    folder = home / "reports" / snapshot.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "taste.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
