"""Settings come from the environment, one variable each."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

from evalbench.config import Settings, _flag, load_settings

VARIABLES = (
    "EVALBENCH_DATA", "EVALBENCH_AUTH", "EVALBENCH_PASSWORD", "EVALBENCH_USERNAME", "EVALBENCH_SANDBOX_URL",
    "EVALBENCH_SANDBOX", "EVALBENCH_CONCURRENCY", "EVALBENCH_MIN_JUSTIFICATION", "EVALBENCH_DEMO", "EVALBENCH_HOST",
    "EVALBENCH_PORT", "EVALBENCH_ALLOWED_HOSTS",
)


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name in VARIABLES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    return monkeypatch


def test_with_nothing_set_the_defaults_are_the_documented_ones(env, tmp_path):
    assert load_settings() == Settings(
        data_dir=tmp_path / "data", password=None, sandbox_url=None, concurrency=8, min_justification=30,
        load_demo=False, host="0.0.0.0", port=8484, auth=True, sandbox_local=False, allowed_hosts=(), username=None,
    )
    assert (tmp_path / "data").is_dir(), "the data directory is made on first start"
    assert load_settings().db_path == tmp_path / "data" / "evalbench.db"


def test_every_variable_is_read(env, tmp_path):
    env.setenv("HOME", str(tmp_path))
    env.setenv("EVALBENCH_DATA", "~/deep/er")
    env.setenv("EVALBENCH_AUTH", " Off ")
    env.setenv("EVALBENCH_PASSWORD", "correct horse")
    env.setenv("EVALBENCH_USERNAME", "  sam  ")
    env.setenv("EVALBENCH_SANDBOX_URL", "http://sandbox:8485//")
    env.setenv("EVALBENCH_SANDBOX", " Local ")
    env.setenv("EVALBENCH_CONCURRENCY", "3")
    env.setenv("EVALBENCH_MIN_JUSTIFICATION", "12")
    env.setenv("EVALBENCH_DEMO", "1")
    env.setenv("EVALBENCH_HOST", "127.0.0.1")
    env.setenv("EVALBENCH_PORT", "9000")
    env.setenv("EVALBENCH_ALLOWED_HOSTS", " Bench.Local , ,lab ")
    assert load_settings() == Settings(
        data_dir=tmp_path / "deep" / "er", password="correct horse", sandbox_url="http://sandbox:8485", concurrency=3,
        min_justification=12, load_demo=True, host="127.0.0.1", port=9000, auth=False, sandbox_local=True,
        allowed_hosts=("bench.local", "lab"), username="sam",
    )
    assert (tmp_path / "deep" / "er").is_dir(), "missing parents are made too"
    load_settings()  # and a directory that is already there is fine
    env.setenv("EVALBENCH_SANDBOX_URL", "http://sandbox:8485/JAX/")
    assert load_settings().sandbox_url == "http://sandbox:8485/JAX", "only slashes are trimmed"


@pytest.mark.parametrize("value", ["off", "0", "false", "no", "OFF", " No "])
def test_sign_in_is_turned_off_by_these_words_only(env, value):
    env.setenv("EVALBENCH_AUTH", value)
    assert load_settings().auth is False


@pytest.mark.parametrize("value", ["", "on", "1", "true", "yes", "nope", "disabled"])
def test_anything_else_leaves_sign_in_on(env, value):
    env.setenv("EVALBENCH_AUTH", value)
    assert load_settings().auth is True


@pytest.mark.parametrize("value", ["1", "true", "yes", "on", "TRUE", " On "])
def test_a_flag_is_set_by_these_words(env, value):
    env.setenv("EVALBENCH_DEMO", value)
    assert _flag("EVALBENCH_DEMO") is True and load_settings().load_demo is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "off", "2", "y"])
def test_a_flag_is_not_set_by_anything_else(env, value):
    env.setenv("EVALBENCH_DEMO", value)
    assert _flag("EVALBENCH_DEMO") is False
    env.delenv("EVALBENCH_DEMO")
    assert _flag("EVALBENCH_DEMO") is False


def test_empty_values_mean_unset_and_numbers_have_floors(env):
    env.setenv("EVALBENCH_PASSWORD", "")
    env.setenv("EVALBENCH_USERNAME", "   ")
    env.setenv("EVALBENCH_SANDBOX_URL", "/")
    env.setenv("EVALBENCH_SANDBOX", "container")
    env.setenv("EVALBENCH_CONCURRENCY", "0")
    env.setenv("EVALBENCH_MIN_JUSTIFICATION", "-5")
    s = load_settings()
    assert (s.password, s.username, s.sandbox_url, s.sandbox_local, s.concurrency, s.min_justification) == (None, None, None, False, 1, 0)
    env.setenv("EVALBENCH_CONCURRENCY", "1")
    env.setenv("EVALBENCH_MIN_JUSTIFICATION", "0")
    env.setenv("EVALBENCH_SANDBOX_URL", "http://sandbox:8485")
    s = load_settings()
    assert (s.concurrency, s.min_justification, s.sandbox_url) == (1, 0, "http://sandbox:8485")
    env.setenv("EVALBENCH_CONCURRENCY", "2")
    env.setenv("EVALBENCH_MIN_JUSTIFICATION", "1")
    assert (load_settings().concurrency, load_settings().min_justification) == (2, 1)


def test_the_signing_key_is_made_once_and_only_the_owner_can_read_it(tmp_path):
    settings = Settings(data_dir=tmp_path, password=None, sandbox_url=None, concurrency=1, min_justification=0,
                        load_demo=False, host="127.0.0.1", port=0)
    key = settings.secret()
    path = Path(tmp_path) / "secret.key"
    assert len(key) == 64 and int(key, 16) >= 0, "32 random bytes, in hex"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert settings.secret() == key == path.read_text().encode(), "the same key on every later call"
    path.write_text("  spaced-out-key \n")
    assert settings.secret() == b"spaced-out-key"
