import gzip
import json
from datetime import UTC, datetime

import httpx
import pytest

from msp_ai.api import InternalApi
from msp_ai.jobs import snapshot

NOW = datetime(2026, 12, 12, 6, 20, tzinfo=UTC)


def _records(name: str, count: int, *, solved_at: str = "2026-12-11T20:00:00Z", drop_field: bool = False):
    for i in range(count):
        record = {"id": f"{name}-{i}", "puzzleId": "p", "solvedAt": solved_at}
        if name != "solves":
            record = {"playerId": f"pl-{i}", "puzzleId": "p", "addedAt": "2026-12-01T00:00:00Z"}
        if drop_field and i == 0:
            record.pop("puzzleId")
        yield record


def _api(counts: dict[str, int], **kwargs) -> InternalApi:
    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        body = "".join(json.dumps(r) + "\n" for r in _records(name, counts[name], **kwargs))
        return httpx.Response(200, content=body)

    return InternalApi("http://web", token=lambda: "t", transport=httpx.MockTransport(handler), sleep=lambda _s: None)


COUNTS = {"solves": 5, "shelf": 3, "wishes": 2, "lends": 1}


def test_writes_every_export_and_a_manifest(tmp_path):
    manifest = snapshot.run(_api(COUNTS), tmp_path, exports=tuple(COUNTS), now=NOW)

    folder = tmp_path / "2026-12-12"
    assert sorted(p.name for p in folder.iterdir()) == [
        "lends.ndjson.gz",
        "manifest.json",
        "shelf.ndjson.gz",
        "solves.ndjson.gz",
        "wishes.ndjson.gz",
    ]
    with gzip.open(folder / "solves.ndjson.gz", "rt") as f:
        assert [json.loads(line)["id"] for line in f] == [f"solves-{i}" for i in range(5)]
    assert manifest["exports"]["solves"]["records"] == 5
    assert manifest["exports"]["solves"]["fields"]["puzzleId"] == {"presence": 1.0, "nullRate": 0.0}
    assert manifest["exports"]["solves"]["newest"] == {"solvedAt": "2026-12-11T20:00:00Z"}
    assert not list(tmp_path.glob("*.partial"))


def test_a_big_drop_fails_and_leaves_nothing_behind(tmp_path):
    snapshot.run(_api({**COUNTS, "solves": 100}), tmp_path, exports=tuple(COUNTS), now=NOW.replace(day=11))

    with pytest.raises(snapshot.SnapshotFailed, match="solves: 70 records, 100 last time"):
        snapshot.run(_api({**COUNTS, "solves": 70}), tmp_path, exports=tuple(COUNTS), now=NOW)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["2026-12-11"]


def test_a_field_that_disappears_fails(tmp_path):
    snapshot.run(_api(COUNTS), tmp_path, exports=tuple(COUNTS), now=NOW.replace(day=11))

    with pytest.raises(snapshot.SnapshotFailed, match="'puzzleId' was in every record"):
        snapshot.run(_api(COUNTS, drop_field=True), tmp_path, exports=tuple(COUNTS), now=NOW)


def test_stale_solves_fail(tmp_path):
    with pytest.raises(snapshot.SnapshotFailed, match="older than 2 days"):
        snapshot.run(_api(COUNTS, solved_at="2026-12-01T00:00:00Z"), tmp_path, exports=tuple(COUNTS), now=NOW)


def test_a_broken_stream_fails_and_leaves_nothing_behind(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content='{"id": 1}\n#export-failed\n')

    api = InternalApi("http://web", token=lambda: "t", transport=httpx.MockTransport(handler), sleep=lambda _s: None)
    with pytest.raises(Exception, match="failed"):
        snapshot.run(api, tmp_path, exports=tuple(COUNTS), now=NOW)
    assert list(tmp_path.iterdir()) == []


def test_null_rate_jump_is_only_a_warning():
    report = snapshot.ExportReport(name="lends", records=10, fields={"toPlayerId": {"presence": 1.0, "nullRate": 0.6}})
    previous = {"records": 10, "fields": {"toPlayerId": {"presence": 1.0, "nullRate": 0.1}}}
    problems, warnings = snapshot.check(report, previous, NOW)
    assert problems == []
    assert warnings == ["lends: 'toPlayerId' null rate 10% -> 60%"]


def test_retention_keeps_recent_days_and_the_first_of_each_month():
    names = [f"2026-{m:02d}-{d:02d}" for m in range(1, 13) for d in (1, 15, 28)]
    keep = snapshot.to_keep(names, keep_daily=3, keep_monthly=2)
    assert keep == {"2026-12-28", "2026-12-15", "2026-12-01", "2026-11-01"}


def test_prune_keeps_reports_and_shadow_in_step(tmp_path):
    root = tmp_path / "snapshots"
    for name in ("2026-11-01", "2026-11-02", "2026-11-03"):
        (root / name).mkdir(parents=True)
        (root / name / "manifest.json").write_text("{}")
        for sibling in ("reports", "shadow"):
            (tmp_path / sibling / name).mkdir(parents=True, exist_ok=True)
    (tmp_path / "reports" / "notes").mkdir()

    snapshot.KEEP_DAILY, before = 1, snapshot.KEEP_DAILY
    try:
        snapshot.prune(root)
    finally:
        snapshot.KEEP_DAILY = before

    # newest daily + first of the month stay
    assert sorted(p.name for p in root.iterdir()) == ["2026-11-01", "2026-11-03"]
    assert sorted(p.name for p in (tmp_path / "shadow").iterdir()) == ["2026-11-01", "2026-11-03"]
    assert sorted(p.name for p in (tmp_path / "reports").iterdir()) == ["2026-11-01", "2026-11-03", "notes"]
