import subprocess

import pytest

from msp_ai.config import PRODUCTION_URL, SANDBOX_URL, Settings, TokenMissing, read_token_for


def _keychain(stdout: str, code: int = 0):
    def run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr="")

    return run


def test_the_environment_wins(monkeypatch):
    monkeypatch.setenv("MSP_INTERNAL_API_TOKEN", "from-env")
    assert read_token_for(PRODUCTION_URL, run=_keychain("from-keychain")) == "from-env"


def test_production_falls_back_to_the_keychain(monkeypatch):
    monkeypatch.delenv("MSP_INTERNAL_API_TOKEN", raising=False)
    assert read_token_for(PRODUCTION_URL, run=_keychain("from-keychain\n")) == "from-keychain"


def test_the_sandbox_never_reads_the_production_keychain(monkeypatch):
    monkeypatch.delenv("MSP_INTERNAL_API_TOKEN", raising=False)
    with pytest.raises(TokenMissing):
        read_token_for(SANDBOX_URL, run=_keychain("production-token"))


def test_a_missing_keychain_item_is_a_clear_error(monkeypatch):
    monkeypatch.delenv("MSP_INTERNAL_API_TOKEN", raising=False)
    with pytest.raises(TokenMissing):
        read_token_for(PRODUCTION_URL, run=_keychain("", code=44))


def test_settings_never_show_a_token(monkeypatch, tmp_path):
    monkeypatch.setenv("MSP_INTERNAL_API_TOKEN", "secret-value")
    monkeypatch.setenv("MSP_AI_HOME", str(tmp_path))
    settings = Settings.from_env()
    assert "secret-value" not in repr(settings)
    assert settings.data_dir == tmp_path / "data"
