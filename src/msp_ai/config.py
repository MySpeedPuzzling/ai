"""Settings and the internal API token.

The token is read at call time and never stored, printed or logged (CLAUDE.md "Secrets"):
- MSP_INTERNAL_API_TOKEN (lily: injected from Infisical into the container's environment)
- else, on a Mac, the Keychain item `msp-internal-api` - the same one the image pipeline uses:
  `security add-generic-password -s msp-internal-api -a "$USER" -w` (paste the token at the prompt).

A base URL other than production takes the token from the environment only, so a sandbox run can never
pick up the production token from the Keychain (production and sandbox are never mixed).
"""

from __future__ import annotations

import getpass
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

PRODUCTION_URL = "https://myspeedpuzzling.com"
SANDBOX_URL = "https://sandbox.myspeedpuzzling.com"
TOKEN_ENV = "MSP_INTERNAL_API_TOKEN"  # noqa: S105 - the variable name, not a secret
BASE_URL_ENV = "MSP_BASE_URL"
HOME_ENV = "MSP_AI_HOME"
FORWARDED_HOST_ENV = "MSP_FORWARDED_HOST"
KEYCHAIN_SERVICE = "msp-internal-api"


class TokenMissing(RuntimeError):
    pass


def read_token_for(base_url: str, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str:
    env = os.environ.get(TOKEN_ENV, "").strip()
    if env:
        return env
    if base_url.rstrip("/") != PRODUCTION_URL:
        raise TokenMissing(f"{base_url} takes the token from {TOKEN_ENV} only")
    try:
        proc = run(
            ["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", getpass.getuser(), "-w"],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as e:
        raise TokenMissing(f"`security` not available and {TOKEN_ENV} not set") from e
    token = (proc.stdout or "").strip()
    if proc.returncode != 0 or not token:
        raise TokenMissing(
            f"no internal API token: set {TOKEN_ENV}, or on a Mac add it with "
            f'`security add-generic-password -s {KEYCHAIN_SERVICE} -a "$USER" -w`'
        )
    return token


@dataclass(frozen=True)
class Settings:
    base_url: str
    home: Path
    forwarded_host: str = ""

    @classmethod
    def from_env(cls) -> Settings:
        base_url = os.environ.get(BASE_URL_ENV, PRODUCTION_URL).rstrip("/")
        home = Path(os.environ.get(HOME_ENV, str(Path.home() / ".local" / "share" / "msp-ai")))
        forwarded_host = os.environ.get(FORWARDED_HOST_ENV, "").strip()
        return cls(base_url=base_url, home=home, forwarded_host=forwarded_host)

    @property
    def forwarded_headers(self) -> dict[str, str]:
        """On lily's private network the jobs call MSP's web directly, not through Traefik (D7, D8): the request must
        look like a proxied one (public Host, https), or trusted hosts / the https redirect answer 400 or 301."""
        if not self.forwarded_host:
            return {}
        return {"Host": self.forwarded_host, "X-Forwarded-Proto": "https", "X-Forwarded-Host": self.forwarded_host}

    @property
    def state_dir(self) -> Path:
        """Small run state (e.g. the previous run's record counts) - private like the data."""
        return self.home / "state"

    @property
    def data_dir(self) -> Path:
        """Exports pulled from MSP. Never inside the repository (.gitignore + test_repository_hygiene)."""
        return self.home / "data"

    @property
    def artifacts_dir(self) -> Path:
        """Trained models and evaluation results: private, never committed or published."""
        return self.home / "artifacts"

    def token(self) -> str:
        return read_token_for(self.base_url)

    def __repr__(self) -> str:  # nothing token-like, ever
        return f"Settings(base_url={self.base_url!r}, home={str(self.home)!r}, forwarded_host={self.forwarded_host!r})"
