"""Sign-in, piece by piece: the stored hash, what a username may be, sessions and the back-off.
tests/test_api.py covers the same ground through the HTTP API."""

from __future__ import annotations

import pytest

from evalbench import auth as auth_module
from evalbench.auth import (
    MAX_USERNAME,
    SESSION_DAYS,
    Auth,
    _digest,
    _same,
    check_hash,
    clean_username,
    hash_password,
    username_key,
)
from evalbench.db import Database
from tests.conftest import make_settings


@pytest.fixture
def owner(tmp_path):
    """An install with sign-in on and no account yet."""
    return Auth(make_settings(tmp_path, auth=True), Database(":memory:"))


class Clock:
    def __init__(self, monkeypatch, start: float = 1_000_000.0):
        self.now = start
        monkeypatch.setattr(auth_module.time, "time", lambda: self.now)
        monkeypatch.setattr(auth_module.time, "monotonic", lambda: self.now)


def test_a_password_is_stored_as_a_salted_scrypt_hash():
    stored = hash_password("correct horse")
    scheme, n, r, p, salt, digest = stored.split("$")
    assert (scheme, n, r, p) == ("scrypt", "16384", "8", "1")
    assert len(bytes.fromhex(salt)) == 16 and len(bytes.fromhex(digest)) == 32
    assert hash_password("correct horse") != stored, "a new salt every time"
    assert check_hash("correct horse", stored)
    assert not check_hash("correct horsf", stored) and not check_hash("", stored)


def test_a_hash_that_is_not_one_is_just_a_wrong_password():
    stored = hash_password("correct horse")
    for broken in ("", "plain text", stored + "$extra", stored.rsplit("$", 1)[0], stored.replace("$16384$", "$many$"),
                   "scrypt$16384$8$1$not-hex$00"):
        assert check_hash("correct horse", broken) is False


def test_usernames_are_compared_without_case_or_width():
    assert username_key("  Owner ") == "owner" == username_key("ＯＷＮＥＲ")
    assert username_key("Straße") == username_key("STRASSE")
    assert username_key("owner") != username_key("owner2")


def test_what_a_username_may_be():
    assert clean_username("  Owner ") == "Owner"
    assert clean_username("ｏｗｎｅｒ") == "owner", "full-width letters are stored as ordinary ones"
    assert clean_username("o" * MAX_USERNAME) == "o" * 64
    for raw, message in (
        (None, "choose a username"),
        ("", "choose a username"),
        ("   ", "choose a username"),
        ("o" * (MAX_USERNAME + 1), "keep the username to 64 characters"),
        ("two words", "a username has no spaces or hidden characters"),
        ("tab\tbed", "a username has no spaces or hidden characters"),
        ("zero\u200bwidth", "a username has no spaces or hidden characters"),
        ("bell\x07", "a username has no spaces or hidden characters"),
    ):
        with pytest.raises(ValueError) as refused:
            clean_username(raw)
        assert str(refused.value) == message
    assert clean_username(42) == "42"
    assert clean_username("Cécile-C") == "Cécile-C", "a capital C is a letter, not a control character"


def test_constant_time_comparison_still_compares():
    assert _same("secret", "secret") and not _same("secret", "secret ") and not _same("secret", "")
    assert _digest("a") != _digest("b") and len(_digest("a")) == 32
    assert _digest("\udc80") == _digest("\udc80") != _digest("?"), "a lone surrogate is hashed, not refused"
    assert _digest("é") == __import__("hashlib").sha256("é".encode()).digest()


def test_the_first_visit_creates_the_one_account(owner):
    assert owner.enabled and owner.setup_required and not owner.username_required
    assert owner.username is None and owner.verify("owner", "correct horse") is False
    assert owner.set_username("early") is False, "there is no account to name yet"
    assert owner.username is None
    assert owner.create_account("Owner", "correct horse") is True
    assert not owner.setup_required and owner.username == "Owner"
    assert owner.verify("owner", "correct horse") and owner.verify(" OWNER ", "correct horse")
    assert not owner.verify("owner", "wrong horse") and not owner.verify("other", "correct horse")
    # A second setup changes nothing: the account that exists stays as it is.
    assert owner.create_account("Intruder", "another password") is False
    assert owner.username == "Owner" and owner.verify("owner", "correct horse")
    assert not owner.verify("intruder", "another password")
    assert owner.set_username("renamed") is False and owner.username == "Owner"


def test_an_install_from_before_usernames_picks_one_once(owner):
    owner.db.set_meta("password_hash", hash_password("correct horse"))
    assert owner.username_required and not owner.setup_required
    assert owner.verify("anything", "correct horse"), "before a username exists only the password counts"
    assert not owner.verify("anything", "wrong horse")
    assert owner.set_username("owner") is True
    assert not owner.username_required and owner.username == "owner"
    assert owner.set_username("again") is False and owner.username == "owner"
    assert not owner.verify("anything", "correct horse") and owner.verify("owner", "correct horse")


def test_an_account_from_the_environment(tmp_path):
    env = Auth(make_settings(tmp_path, auth=True, password="from the env", username="boss"), Database(":memory:"))
    assert not env.setup_required and not env.username_required and env.username == "boss"
    assert env.verify("Boss", "from the env") and not env.verify("boss", "from the en") and not env.verify("bos", "from the env")
    assert env.create_account("other", "another password") is False
    off = Auth(make_settings(tmp_path, auth=False), Database(":memory:"))
    assert not off.enabled and not off.setup_required and not off.username_required
    assert off.valid(None) and off.valid("anything"), "with sign-in off every request is let in"


def test_a_session_is_a_signed_cookie_that_runs_out(owner, monkeypatch):
    clock = Clock(monkeypatch)
    assert owner.valid(owner.new_session()) is False, "no session before there is an account"
    owner.create_account("owner", "correct horse")
    token = owner.new_session()
    issued, signature = token.split(".")
    assert issued == "1000000" and len(signature) == 64
    assert owner.valid(token)
    for forged in (None, "", issued, signature, f"{issued}.{'0' * 64}", f"{int(issued) + 1}.{signature}", f"x{issued}.{signature}",
                   f"-1.{signature}", token + "0"):
        assert owner.valid(forged) is False, forged
    clock.now += SESSION_DAYS * 86400
    assert owner.valid(token), "good for thirty days to the second"
    clock.now += 1
    assert not owner.valid(token)


def test_changing_the_account_ends_every_session(owner, monkeypatch):
    Clock(monkeypatch)
    owner.create_account("owner", "correct horse")
    token = owner.new_session()
    owner.db.set_meta("username", "renamed")
    assert not owner.valid(token)
    owner.db.set_meta("username", "OWNER")
    assert owner.valid(token), "the same name in another case is the same account"
    owner.db.set_meta("password_hash", hash_password("correct horse"))
    assert not owner.valid(token), "a new password, even the same words, is a new hash"


def test_sessions_of_two_installs_are_not_interchangeable(tmp_path, monkeypatch):
    Clock(monkeypatch)
    one = Auth(make_settings(tmp_path / "one", auth=True, password="shared words", username="owner"), Database(":memory:"))
    two = Auth(make_settings(tmp_path / "two", auth=True, password="shared words", username="owner"), Database(":memory:"))
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()
    assert one.valid(one.new_session()) and not two.valid(one.new_session()), "each install signs with its own key"


def test_five_misses_in_a_minute_pause_further_tries(owner, monkeypatch):
    clock = Clock(monkeypatch)
    for _ in range(4):
        owner.failed("10.0.0.1")
        clock.now += 1
    assert not owner.throttled("10.0.0.1")
    owner.failed("10.0.0.1")
    assert owner.throttled("10.0.0.1") and not owner.throttled("10.0.0.2"), "each client has its own count"
    # The first miss was at second 0 and the fifth at second 4: the pause lifts when the first is a minute old.
    clock.now = 1_000_000.0 + 60
    assert owner.throttled("10.0.0.1"), "a miss exactly a minute old still counts"
    clock.now += 0.5
    assert not owner.throttled("10.0.0.1")
    owner.failed("10.0.0.1")
    assert owner.throttled("10.0.0.1")
    owner.failed("10.0.0.2")
    owner.succeeded("10.0.0.1")
    assert not owner.throttled("10.0.0.1"), "signing in clears the count"
    for _ in range(4):
        owner.failed("10.0.0.2")
    assert owner.throttled("10.0.0.2"), "and only that client's"
    owner.succeeded("never seen")
