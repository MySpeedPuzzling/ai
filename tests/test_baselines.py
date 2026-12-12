import gzip
import json

from msp_ai.jobs import baselines
from msp_ai.snapshots import latest


def _write(folder, name, records):
    with gzip.open(folder / f"{name}.ndjson.gz", "wt") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")


def _snapshot(tmp_path):
    folder = tmp_path / "snapshots" / "2026-12-12"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(json.dumps({"createdAt": "2026-12-12T06:00:00Z", "exports": {}}))
    old, new = "2026-09-01T00:00:00Z", "2026-11-20T00:00:00Z"
    solves = []
    # p1..p5 all solved A, B, C long ago; "hot" is popular; p1 and p2 touch "hot" / "rare" in the holdout window
    for i in range(1, 6):
        for puzzle in ("A", "B", "C"):
            solves.append({"playerId": f"p{i}", "puzzleId": puzzle, "solvedAt": old})
    for i in range(3, 6):
        solves.append({"playerId": f"p{i}", "puzzleId": "hot", "solvedAt": old})
    solves.append({"playerId": "p1", "puzzleId": "hot", "solvedAt": new})
    solves.append({"playerId": "p2", "puzzleId": "rare", "solvedAt": new})
    _write(folder, "solves", solves)
    _write(
        folder,
        "shelf",
        [
            {"playerId": "p1", "puzzleId": "X", "addedAt": old},
            {"playerId": "p2", "puzzleId": "Y", "addedAt": old},
        ],
    )
    _write(
        folder,
        "wishes",
        [
            {"playerId": "p1", "puzzleId": "Y", "addedAt": old},
            {"playerId": "p2", "puzzleId": "X", "addedAt": old},
        ],
    )
    _write(folder, "lends", [])
    _write(folder, "catalogue", [{"id": p} for p in ("A", "B", "C", "hot", "rare", "X", "Y")])
    _write(
        folder,
        "market",
        [
            {"kind": "listing", "status": "published", "listingType": "swap", "sellerId": "p1", "puzzleId": "X"},
        ],
    )
    _write(
        folder,
        "notifications",
        [
            {
                "id": "n1",
                "playerId": "p1",
                "type": "T",
                "createdAt": "2026-11-01T08:00:00Z",
                "readAt": "2026-11-01T10:00:00Z",
            },
            {"id": "n2", "playerId": "p1", "type": "T", "createdAt": "2026-11-02T08:00:00Z", "readAt": None},
            {"id": "n3", "playerId": "p2", "type": "T", "createdAt": "2026-12-11T08:00:00Z", "readAt": None},
        ],
    )
    decisions = []
    for i in range(30):
        decisions.append(
            {
                "kind": "change_request",
                "id": f"c{i}",
                "subjectId": f"c{i}",
                "puzzleId": "A",
                "puzzleIds": None,
                "createdAt": f"2026-10-{i % 28 + 1:02d}T00:00:00Z",
                "decidedAt": f"2026-10-{i % 28 + 1:02d}T12:00:00Z",
                "outcome": "rejected" if i % 3 == 0 else "approved",
                "fields": ["name"] if i % 3 == 0 else ["ean"],
                "source": "player",
            }
        )
    _write(folder, "decisions", decisions)
    return latest(tmp_path / "snapshots")


def test_taste_split_and_popularity_finds_the_popular_puzzle(tmp_path):
    report = baselines.taste(_snapshot(tmp_path))
    assert report["players"] == 2 and report["testPairs"] == 2
    # popularity ranks only puzzles touched before the cutoff: p1's "hot" is found, p2's "rare" cannot be
    assert report["baselines"]["popularity_all_time"]["hit@20"] == 0.5
    assert report["cutoff"] == "2026-10-13T06:00:00Z"


def test_swaps_count_mutual_pairs(tmp_path):
    report = baselines.swaps(_snapshot(tmp_path))
    assert report["pairsOnShelves"] == 1
    assert report["playersWithAPairOnShelves"] == 2
    assert report["pairsOnSwapListings"] == 0  # only p1 offers for swap


def test_notifications_skip_the_last_week(tmp_path):
    report = baselines.notifications(_snapshot(tmp_path))
    assert report["sent"] == 2
    assert report["readRate"] == 0.5
    assert report["byType"]["T"]["medianHoursToRead"] == 2.0


def test_moderation_rule_beats_majority(tmp_path):
    report = baselines.moderation(_snapshot(tmp_path))["change_request"]
    assert report["decided"] == 30
    assert report["approvalByField"]["name"]["approvalRate"] == 0.0
    rule = report["ruleBaseline"]
    assert rule["accuracyRule"] == 1.0
    assert rule["accuracyRule"] > rule["accuracyMajority"]


def test_run_writes_aggregates_only(tmp_path):
    report = baselines.run(_snapshot(tmp_path), tmp_path / "reports")
    text = (tmp_path / "reports" / "2026-12-12" / "baselines.json").read_text()
    assert json.loads(text) == json.loads(json.dumps(report))
    assert "p1" not in text and "p2" not in text
