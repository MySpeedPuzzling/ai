"""Client of MySpeedPuzzling's internal API - the only way this repository reads or writes MSP data (D2).

- Reads: export endpoints stream NDJSON, one record per line (docs/architecture.md "Exports").
- Writes: intake endpoints take batches of results; MSP stores them through its own handlers.
- The token is fetched per request and never kept on the client.
- 429 / 5xx / network errors: retry with backoff (Retry-After honoured); other 4xx: typed errors, no retry.
"""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable, Iterator
from typing import Any

import httpx

from . import USER_AGENT

log = logging.getLogger(__name__)


class ApiError(RuntimeError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


class Unauthorized(ApiError):
    pass


class NotFound(ApiError):
    pass


class ExportFailed(RuntimeError):
    """MSP ended an export with its failure line, or the stream broke off - discard what was read and start again."""


EXPORT_FAILED_LINE = "#export-failed"


class InternalApi:
    def __init__(
        self,
        base_url: str,
        token: Callable[[], str],
        *,
        transport: httpx.BaseTransport | None = None,
        retries: int = 4,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 120.0,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self._token = token
        self._retries = retries
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            transport=transport,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json", **(extra_headers or {})},
        )

    def close(self) -> None:
        self._http.close()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}"}

    @staticmethod
    def _raise_for(response: httpx.Response) -> None:
        status = response.status_code
        if status < 400:
            return
        message = response.text[:300]
        if status in (401, 403):
            raise Unauthorized(status, "the internal API refused the token")
        if status == 404:
            raise NotFound(status, message)
        raise ApiError(status, message)

    def _retryable(self, attempt: int, response: httpx.Response | None) -> bool:
        if attempt >= self._retries:
            return False
        if response is not None and response.status_code not in (429, 500, 502, 503, 504):
            return False
        wait = 2.0**attempt
        if response is not None and (retry_after := response.headers.get("Retry-After", "")).isdigit():
            wait = float(retry_after)
        log.info("retrying in %.0f s (attempt %d)", wait, attempt + 1)
        self._sleep(wait)
        return True

    def get_json(self, path: str, params: dict[str, Any] | None = None) -> Any:
        attempt = 0
        while True:
            try:
                response = self._http.get(path, params=params, headers=self._headers())
            except httpx.TransportError:
                if self._retryable(attempt, None):
                    attempt += 1
                    continue
                raise
            if response.status_code >= 400 and self._retryable(attempt, response):
                attempt += 1
                continue
            self._raise_for(response)
            return response.json()

    def stream_export(self, name: str) -> Iterator[dict[str, Any]]:
        """Yields the records of `/internal-api/ai/exports/{name}`, one NDJSON line each.

        All or nothing: MSP ends a failed export with the line `#export-failed` (ExportFailed); a dropped connection or
        a cut-off last line raises too. A PHP fatal error can end the stream without that line - the caller checks the
        record count is plausible (docs/architecture.md "Exports"). Exports take no query parameters (MSP answers 400).
        """
        attempt = 0
        while True:
            with self._http.stream("GET", f"/internal-api/ai/exports/{name}", headers=self._headers()) as response:
                if response.status_code >= 400:
                    response.read()
                    if self._retryable(attempt, response):
                        attempt += 1
                        continue
                    self._raise_for(response)
                try:
                    for line in response.iter_lines():
                        if not line.strip():
                            continue
                        if line.strip() == EXPORT_FAILED_LINE:
                            raise ExportFailed(f"MSP reported the export {name!r} as failed")
                        yield json.loads(line)
                except (httpx.TransportError, json.JSONDecodeError) as e:
                    raise ExportFailed(f"the export {name!r} broke off: {e}") from e
                return

    def post_results(self, name: str, records: list[dict[str, Any]]) -> Any:
        """Sends one batch of results to `/internal-api/ai/results/{name}`."""
        attempt = 0
        while True:
            try:
                response = self._http.post(
                    f"/internal-api/ai/results/{name}", json={"records": records}, headers=self._headers()
                )
            except httpx.TransportError:
                if self._retryable(attempt, None):
                    attempt += 1
                    continue
                raise
            if response.status_code >= 400 and self._retryable(attempt, response):
                attempt += 1
                continue
            self._raise_for(response)
            return response.json() if response.content else None
