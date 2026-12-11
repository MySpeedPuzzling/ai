import json

import httpx
import pytest

from msp_ai.api import ExportFailed, InternalApi, Unauthorized


def _api(handler, **kwargs) -> InternalApi:
    return InternalApi(
        "https://msp.test", token=lambda: "t", transport=httpx.MockTransport(handler), sleep=lambda _s: None, **kwargs
    )


def test_an_export_streams_one_record_per_line():
    rows = [{"playerId": "a", "puzzleId": "p1"}, {"playerId": "b", "puzzleId": "p2"}]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal-api/ai/exports/shelf"
        assert request.headers["Authorization"] == "Bearer t"
        return httpx.Response(200, content="\n".join(json.dumps(r) for r in rows) + "\n\n")

    assert list(_api(handler).stream_export("shelf")) == rows


def test_a_busy_server_is_retried():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) < 3:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return httpx.Response(200, json={"stored": 2})

    assert _api(handler).post_results("taste", [{"a": 1}, {"a": 2}]) == {"stored": 2}
    assert len(calls) == 3


def test_a_refused_token_is_not_retried():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(401)

    with pytest.raises(Unauthorized):
        _api(handler).get_json("/internal-api/ai/ping")
    assert len(calls) == 1


def test_retries_end():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    with pytest.raises(Exception, match="503"):
        _api(handler, retries=2).get_json("/x")


def test_a_failed_export_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content='{"playerId": "a"}\n#export-failed\n')

    with pytest.raises(ExportFailed):
        list(_api(handler).stream_export("solves"))


def test_a_cut_off_last_line_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content='{"playerId": "a"}\n{"playerId": "b", "puz')

    with pytest.raises(ExportFailed):
        list(_api(handler).stream_export("solves"))
