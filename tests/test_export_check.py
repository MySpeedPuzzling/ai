import json

import httpx
import pytest

from msp_ai.api import InternalApi
from msp_ai.config import Settings
from msp_ai.jobs import export_check


def _api(lines_per_export: dict[str, int]) -> InternalApi:
    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        body = "".join(json.dumps({"id": i}) + "\n" for i in range(lines_per_export[name]))
        return httpx.Response(200, content=body)

    return InternalApi("http://web", token=lambda: "t", transport=httpx.MockTransport(handler), sleep=lambda _s: None)


def test_counts_every_export_and_remembers_them(tmp_path):
    state = tmp_path / "state" / "counts.json"
    counts = export_check.run(_api({"solves": 5, "shelf": 3, "wishes": 2, "lends": 1}), state)

    assert [(c.name, c.records) for c in counts] == [("solves", 5), ("shelf", 3), ("wishes", 2), ("lends", 1)]
    assert json.loads(state.read_text()) == {"solves": 5, "shelf": 3, "wishes": 2, "lends": 1}


def test_a_big_drop_fails_and_keeps_the_previous_counts(tmp_path):
    state = tmp_path / "counts.json"
    state.write_text(json.dumps({"solves": 100, "shelf": 3, "wishes": 2, "lends": 1}))

    with pytest.raises(export_check.ExportCountDropped, match="solves"):
        export_check.run(_api({"solves": 70, "shelf": 3, "wishes": 2, "lends": 1}), state)
    assert json.loads(state.read_text())["solves"] == 100


def test_a_direct_call_looks_like_a_proxied_one(monkeypatch, tmp_path):
    monkeypatch.setenv("MSP_FORWARDED_HOST", "myspeedpuzzling.com")
    monkeypatch.setenv("MSP_AI_HOME", str(tmp_path))
    headers = Settings.from_env().forwarded_headers
    assert headers["Host"] == "myspeedpuzzling.com"
    assert headers["X-Forwarded-Proto"] == "https"


def test_no_forwarded_host_means_no_extra_headers(monkeypatch, tmp_path):
    monkeypatch.delenv("MSP_FORWARDED_HOST", raising=False)
    monkeypatch.setenv("MSP_AI_HOME", str(tmp_path))
    assert Settings.from_env().forwarded_headers == {}
