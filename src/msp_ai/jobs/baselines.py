"""Job `baselines`: the bars every shadow model must beat, measured on the newest snapshot (roadmap phase C, D6).

One report per run, aggregates only (counts, rates, metrics - never a record), written to
`<home>/reports/<snapshot>/baselines.json`; the numbers go into the journal by hand.

- **C1 taste** - time split: everything a player touched (shelf, wish, solve, borrowed) up to `cutoff` is known, the
  puzzles they first touched in the `HOLDOUT_DAYS` after it are the test set. Baselines rank puzzles the player has not
  touched: popularity (all time, last 30 days) and random. Metrics @K: hit rate, recall, nDCG. The split is defined by
  the snapshot and the cutoff, so it can be rebuilt from the kept monthly snapshot.
- **C2 swaps** - two-way opportunities: A owns a puzzle B wishes for and B owns one A wishes for. Counted on all
  shelves (no opt-in exists yet, AI-90) and on what is offered for swap on the marketplace (real willingness).
- **C3 notifications** - read rate by type, hour and recipient volume, on the window where reads are complete (older
  read follow notifications are pruned after 90 days; the newest week has not had time to be read).
- **C4 moderation** - outcomes and time to decision; the accuracy of the simple rule a triage model must beat
  (majority outcome per source + field set), trained on the first 80 % in time, measured on the last 20 %.
"""

from __future__ import annotations

import json
import logging
import math
import random
import statistics
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from ..snapshots import Snapshot, parse_time

log = logging.getLogger(__name__)

K = 20
HOLDOUT_DAYS = 60
MIN_KNOWN = 3
NOTIFICATION_WINDOW = (timedelta(days=90), timedelta(days=7))


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


# --- C1 taste -------------------------------------------------------------------------------------------------------


def interactions(snapshot: Snapshot) -> dict[str, dict[str, str]]:
    """player -> puzzle -> the first moment the player touched it (owned, wished, solved or borrowed)."""
    first: dict[str, dict[str, str]] = defaultdict(dict)

    def touch(player: str | None, puzzle: str, at: str | None) -> None:
        if not player or not at:
            return
        seen = first[player].get(puzzle)
        if seen is None or at < seen:
            first[player][puzzle] = at

    for r in snapshot.records("solves"):
        touch(r["playerId"], r["puzzleId"], r["solvedAt"])
    for name in ("shelf", "wishes"):
        for r in snapshot.records(name):
            touch(r["playerId"], r["puzzleId"], r["addedAt"])
    for r in snapshot.records("lends"):
        touch(r["toPlayerId"], r["puzzleId"], r["at"])
    return first


def _ranking(scores: dict[str, float]) -> list[str]:
    return [p for p, _ in sorted(scores.items(), key=lambda item: (-item[1], item[0]))]


def _top_unseen(ranking: list[str], seen: set[str], k: int) -> list[str]:
    out = []
    for puzzle in ranking:
        if puzzle not in seen:
            out.append(puzzle)
            if len(out) == k:
                break
    return out


def _metrics(top: list[str], relevant: set[str], k: int) -> tuple[float, float, float]:
    hits = [1 if p in relevant else 0 for p in top[:k]]
    hit = 1.0 if any(hits) else 0.0
    recall = sum(hits) / min(len(relevant), k)
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    ideal = sum(1 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return hit, recall, dcg / ideal if ideal else 0.0


@dataclass
class TasteSplit:
    """The C1 time split: what each player touched up to `cutoff` (known) and first touched after it (test)."""

    cutoff: str
    first: dict[str, dict[str, str]]
    known: dict[str, set[str]]
    test: dict[str, set[str]]
    all_time: Counter[str]
    recent: Counter[str]


def taste_split(snapshot: Snapshot) -> TasteSplit:
    end = snapshot.created_at
    cutoff = end - timedelta(days=HOLDOUT_DAYS)
    cutoff_iso, recent_iso = _iso(cutoff), _iso(cutoff - timedelta(days=30))
    first = interactions(snapshot)
    all_time: Counter[str] = Counter()
    recent: Counter[str] = Counter()
    known: dict[str, set[str]] = {}
    test: dict[str, set[str]] = {}
    for player, puzzles in first.items():
        before = {p for p, at in puzzles.items() if at <= cutoff_iso}
        after = {p for p, at in puzzles.items() if at > cutoff_iso}
        for p in before:
            all_time[p] += 1
            if puzzles[p] > recent_iso:
                recent[p] += 1
        if len(before) >= MIN_KNOWN and after:
            known[player], test[player] = before, after
    return TasteSplit(cutoff_iso, first, known, test, all_time, recent)


def evaluate(split: TasteSplit, recommend: Callable[[str, set[str]], list[str]]) -> dict[str, float]:
    """Average hit / recall / nDCG @K of `recommend(player, known) -> ranked unseen puzzles` over the test players."""
    sums = [0.0, 0.0, 0.0]
    for player, relevant in split.test.items():
        for i, v in enumerate(_metrics(recommend(player, split.known[player])[:K], relevant, K)):
            sums[i] += v
    return _averaged(sums, len(split.test))


def taste(snapshot: Snapshot, seed: int = 7) -> dict[str, Any]:
    split = taste_split(snapshot)
    catalogue = sorted(
        {r["id"] for r in snapshot.records("catalogue")} if snapshot.has("catalogue") else split.all_time
    )
    rng = random.Random(seed)  # noqa: S311 - a reproducible baseline, not security
    results: dict[str, dict[str, float]] = {}
    for name, counts in (("popularity_all_time", split.all_time), ("popularity_last_30_days", split.recent)):
        ranking = _ranking(dict(counts))
        results[name] = evaluate(split, lambda _p, known, r=ranking: _top_unseen(r, known, K))
    results["random"] = evaluate(
        split,
        lambda _p, known: _top_unseen(rng.sample(catalogue, min(len(catalogue), K + len(known))), known, K),
    )
    return {
        "cutoff": split.cutoff,
        "holdoutDays": HOLDOUT_DAYS,
        "k": K,
        "players": len(split.test),
        "testPairs": sum(len(v) for v in split.test.values()),
        "medianKnown": statistics.median(len(v) for v in split.known.values()) if split.known else 0,
        "medianNew": statistics.median(len(v) for v in split.test.values()) if split.test else 0,
        "baselines": results,
    }


def _averaged(sums: list[float], n: int) -> dict[str, float]:
    return {
        f"hit@{K}": round(sums[0] / n, 4) if n else 0.0,
        f"recall@{K}": round(sums[1] / n, 4) if n else 0.0,
        f"ndcg@{K}": round(sums[2] / n, 4) if n else 0.0,
    }


# --- C2 swaps -------------------------------------------------------------------------------------------------------


def _mutual_pairs(owns: dict[str, set[str]], wishes: dict[str, set[str]]) -> set[tuple[str, str]]:
    """Unordered player pairs where each owns something the other wishes for."""
    wishers: dict[str, set[str]] = defaultdict(set)
    for player, puzzles in wishes.items():
        for p in puzzles:
            wishers[p].add(player)
    gives: dict[str, set[str]] = defaultdict(set)  # A -> players A could give something to
    for player, puzzles in owns.items():
        for p in puzzles:
            gives[player] |= wishers.get(p, set()) - {player}
    return {(a, b) for a, targets in gives.items() for b in targets if a < b and a in gives.get(b, set())}


def swaps(snapshot: Snapshot) -> dict[str, Any]:
    owns: dict[str, set[str]] = defaultdict(set)
    wishes: dict[str, set[str]] = defaultdict(set)
    for r in snapshot.records("shelf"):
        owns[r["playerId"]].add(r["puzzleId"])
    for r in snapshot.records("wishes"):
        wishes[r["playerId"]].add(r["puzzleId"])
    offered: dict[str, set[str]] = defaultdict(set)
    if snapshot.has("market"):
        for r in snapshot.records("market"):
            if r["kind"] == "listing" and r["status"] == "published" and r["listingType"] in ("swap", "both"):
                offered[r["sellerId"]].add(r["puzzleId"])

    shelves = _mutual_pairs(owns, wishes)
    listed = _mutual_pairs(offered, wishes)

    def players(pairs: set[tuple[str, str]]) -> int:
        return len({p for pair in pairs for p in pair})

    return {
        "wishers": len(wishes),
        "owners": len(owns),
        "swapOfferers": len(offered),
        "pairsOnShelves": len(shelves),
        "playersWithAPairOnShelves": players(shelves),
        "pairsOnSwapListings": len(listed),
        "playersWithAPairOnSwapListings": players(listed),
    }


# --- C3 notifications -----------------------------------------------------------------------------------------------


def notifications(snapshot: Snapshot) -> dict[str, Any]:
    end = snapshot.created_at
    start_iso, stop_iso = _iso(end - NOTIFICATION_WINDOW[0]), _iso(end - NOTIFICATION_WINDOW[1])
    by_type: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    by_hour: dict[int, list[int]] = defaultdict(lambda: [0, 0])
    per_player: Counter[str] = Counter()
    read_by_player: Counter[str] = Counter()
    hours_to_read: dict[str, list[float]] = defaultdict(list)
    for r in snapshot.records("notifications"):
        if not (start_iso <= r["createdAt"] < stop_iso):
            continue
        was_read = r["readAt"] is not None
        by_type[r["type"]][0] += 1
        by_type[r["type"]][1] += was_read
        by_hour[int(r["createdAt"][11:13])][0] += 1
        by_hour[int(r["createdAt"][11:13])][1] += was_read
        per_player[r["playerId"]] += 1
        read_by_player[r["playerId"]] += was_read
        if was_read and len(hours_to_read[r["type"]]) < 50_000:
            delta = parse_time(r["readAt"]) - parse_time(r["createdAt"])
            hours_to_read[r["type"]].append(delta.total_seconds() / 3600)

    volume: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for player, sent in per_player.items():
        bucket = "1-9" if sent < 10 else "10-99" if sent < 100 else "100-999" if sent < 1000 else "1000+"
        volume[bucket][0] += 1
        volume[bucket][1] += sent
        volume[bucket][2] += read_by_player[player]

    total = sum(v[0] for v in by_type.values())
    read = sum(v[1] for v in by_type.values())
    return {
        "window": [start_iso, stop_iso],
        "sent": total,
        "readRate": round(read / total, 4) if total else 0.0,
        "byType": {
            t: {
                "sent": v[0],
                "readRate": round(v[1] / v[0], 4),
                "medianHoursToRead": round(statistics.median(hours_to_read[t]), 1) if hours_to_read[t] else None,
            }
            for t, v in sorted(by_type.items(), key=lambda item: -item[1][0])
        },
        "byHourUtc": {h: round(v[1] / v[0], 4) for h, v in sorted(by_hour.items())},
        "byRecipientVolume": {
            b: {"players": v[0], "sent": v[1], "readRate": round(v[2] / v[1], 4)} for b, v in sorted(volume.items())
        },
    }


# --- C4 moderation --------------------------------------------------------------------------------------------------


def moderation(snapshot: Snapshot) -> dict[str, Any]:
    decisions = list(snapshot.records("decisions"))
    out: dict[str, Any] = {}
    for kind in ("change_request", "merge_request", "time_verification"):
        rows = [d for d in decisions if d["kind"] == kind]
        days = [
            (parse_time(d["decidedAt"]) - parse_time(d["createdAt"])).total_seconds() / 86400
            for d in rows
            if d["createdAt"] and d["decidedAt"]
        ]
        out[kind] = {
            "decided": len(rows),
            "outcomes": dict(Counter(d["outcome"] for d in rows).most_common()),
            "bySource": {
                str(s): dict(Counter(d["outcome"] for d in rows if d["source"] == s).most_common())
                for s in sorted({d["source"] for d in rows}, key=str)
            },
            "medianDaysToDecision": round(statistics.median(days), 2) if days else None,
        }

    changes = sorted(
        (d for d in decisions if d["kind"] == "change_request" and d["outcome"] in ("approved", "rejected")),
        key=lambda d: d["decidedAt"] or "",
    )
    field_rates: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for d in changes:
        for f in d["fields"] or []:
            field_rates[f][0] += 1
            field_rates[f][1] += d["outcome"] == "approved"
    out["change_request"]["approvalByField"] = {
        f: {"requests": v[0], "approvalRate": round(v[1] / v[0], 4)}
        for f, v in sorted(field_rates.items(), key=lambda item: -item[1][0])
    }
    out["change_request"]["ruleBaseline"] = _rule_baseline(changes)
    return out


def _rule_baseline(changes: list[dict[str, Any]]) -> dict[str, Any]:
    """Majority outcome per (source, field set), else per source, else overall - first 80 % in time vs last 20 %."""
    if len(changes) < 20:
        return {}
    split = int(len(changes) * 0.8)
    train, test = changes[:split], changes[split:]

    def key(d: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
        return str(d["source"]), tuple(sorted(d["fields"] or []))

    by_key: dict[Any, Counter[str]] = defaultdict(Counter)
    by_source: dict[str, Counter[str]] = defaultdict(Counter)
    overall: Counter[str] = Counter()
    for d in train:
        by_key[key(d)][d["outcome"]] += 1
        by_source[str(d["source"])][d["outcome"]] += 1
        overall[d["outcome"]] += 1
    majority = overall.most_common(1)[0][0]

    def predict(d: dict[str, Any]) -> str:
        for table, k in ((by_key, key(d)), (by_source, str(d["source"]))):
            if table.get(k):
                return table[k].most_common(1)[0][0]
        return majority

    correct_rule = sum(predict(d) == d["outcome"] for d in test)
    correct_majority = sum(majority == d["outcome"] for d in test)
    rejected = [d for d in test if d["outcome"] == "rejected"]
    flagged = [d for d in test if predict(d) == "rejected"]
    caught = sum(d["outcome"] == "rejected" for d in flagged)
    return {
        "train": len(train),
        "test": len(test),
        "majorityOutcome": majority,
        "accuracyMajority": round(correct_majority / len(test), 4),
        "accuracyRule": round(correct_rule / len(test), 4),
        "rejectedInTest": len(rejected),
        "rejectPrecision": round(caught / len(flagged), 4) if flagged else None,
        "rejectRecall": round(caught / len(rejected), 4) if rejected else None,
    }


# --- run ------------------------------------------------------------------------------------------------------------


def run(snapshot: Snapshot, reports_root: Path) -> dict[str, Any]:
    report: dict[str, Any] = {"snapshot": snapshot.name}
    for name, fn in (("taste", taste), ("swaps", swaps), ("notifications", notifications), ("moderation", moderation)):
        report[name] = fn(snapshot)
        log.info("baseline %s done", name)
    folder = reports_root / snapshot.name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "baselines.json").write_text(json.dumps(report, indent=2) + "\n")
    return report
