"""Suites and models as they are stored: what a model's settings are allowed to be, and what the
suite and model lists report."""

from __future__ import annotations

import pytest

from evalbench.db import Database
from evalbench.runner import create_run
from evalbench.store import (
    PALETTE,
    clean_model,
    create_model,
    get_model,
    install_bundled_suites,
    list_models,
    list_suites,
    load_suite,
    remove_model,
    save_suite,
    save_suite_structured,
    suite_payload,
    update_model,
)
from evalbench.suites import SuiteError, parse_suite, task_hash
from tests.workspace import SUITE, tiny_workspace

LOCAL = {"provider": "openai-compatible", "model": "qwen3-8b", "base_url": "http://localhost:1234/v1"}


def test_a_models_settings_with_nothing_but_the_essentials():
    assert clean_model({"provider": "anthropic", "model": " claude-haiku-5-5 "}) == {
        "label": "claude-haiku-5-5", "provider": "anthropic", "base_url": None, "model": "claude-haiku-5-5",
        "api_key_env": None, "params": {}, "concurrency": 4, "color": "", "price_in": None, "price_out": None,
    }
    # A local server answers one request at a time unless told otherwise.
    assert clean_model(LOCAL) == {
        "label": "qwen3-8b", "provider": "openai-compatible", "base_url": "http://localhost:1234/v1", "model": "qwen3-8b",
        "api_key_env": None, "params": {}, "concurrency": 1, "color": "", "price_in": None, "price_out": None,
    }
    assert clean_model({"provider": "openai", "model": "gpt-x"})["concurrency"] == 4


def test_every_setting_of_a_model_is_kept():
    assert clean_model({
        "provider": "openai-compatible", "model": "qwen3-8b", "label": "  Qwen 8B  ", "base_url": " https://gw.example/v1// ",
        "api_key_env": " GATEWAY_API_KEY ", "params": {"max_tokens": "512", "temperature": "0.7", "timeout": "90"},
        "concurrency": "3", "color": " #123456 ", "price_in": "0.15", "price_out": 0.6,
    }) == {
        "label": "Qwen 8B", "provider": "openai-compatible", "base_url": "https://gw.example/v1", "model": "qwen3-8b",
        "api_key_env": "GATEWAY_API_KEY", "params": {"max_tokens": 512, "temperature": 0.7, "timeout": 90},
        "concurrency": 3, "color": "#123456", "price_in": 0.15, "price_out": 0.6,
    }


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"model": "x"}, "provider must be one of anthropic, openai, openai-compatible"),
        ({"provider": "mistral", "model": "x"}, "provider must be one of anthropic, openai, openai-compatible"),
        ({"provider": "anthropic"}, "model id is required"),
        ({"provider": "anthropic", "model": "   "}, "model id is required"),
        ({"provider": "openai-compatible", "model": "x"}, "an OpenAI-compatible model needs a base URL"),
        ({"provider": "openai-compatible", "model": "x", "base_url": " / "}, "an OpenAI-compatible model needs a base URL"),
        ({**LOCAL, "base_url": "localhost:1234"}, "base URL must start with http:// or https://"),
        ({**LOCAL, "base_url": "ftp://localhost"}, "base URL must start with http:// or https://"),
        ({"provider": "anthropic", "model": "x", "base_url": "xhttp://a"}, "base URL must start with http:// or https://"),
        ({**LOCAL, "api_key_env": "EVALBENCH_PASSWORD"}, "'EVALBENCH_PASSWORD' is not allowed as a key variable"),
        ({**LOCAL, "price_in": -0.01}, "a price is dollars per million tokens, zero or more"),
        ({**LOCAL, "price_out": 100000.01}, "a price is dollars per million tokens, zero or more"),
    ],
)
def test_a_model_that_cannot_be_meant_is_refused_in_a_sentence(data, message):
    with pytest.raises(ValueError) as refused:
        clean_model(data)
    assert str(refused.value).startswith(message)


def test_a_base_url_may_be_http_or_https():
    assert clean_model({**LOCAL, "base_url": "http://a/v1"})["base_url"] == "http://a/v1"
    assert clean_model({**LOCAL, "base_url": "https://a/v1/"})["base_url"] == "https://a/v1"
    assert clean_model({**LOCAL, "base_url": "https://a/JAX/"})["base_url"] == "https://a/JAX", "only slashes are trimmed"
    assert clean_model({"provider": "openai", "model": "x", "base_url": ""})["base_url"] is None


def test_a_label_is_cut_at_sixty_characters_and_defaults_to_the_model():
    assert clean_model({**LOCAL, "label": "L" * 61})["label"] == "L" * 60
    assert clean_model({**LOCAL, "label": "L" * 60})["label"] == "L" * 60
    assert clean_model({**LOCAL, "label": ""})["label"] == "qwen3-8b"
    assert clean_model({**LOCAL, "label": None})["label"] == "qwen3-8b"


def test_parameters_are_clamped_to_what_a_provider_accepts():
    params = lambda provider="openai", **raw: clean_model({"provider": provider, "model": "x", "params": raw, **(LOCAL if provider == "openai-compatible" else {})})["params"]  # noqa: E731
    assert params(max_tokens=0) == {"max_tokens": 1}
    assert params(max_tokens=1) == {"max_tokens": 1}
    assert params(max_tokens=128000) == {"max_tokens": 128000}
    assert params(max_tokens=128001) == {"max_tokens": 128000}
    assert params(max_tokens="") == {} and params(max_tokens=None) == {}
    assert params(temperature=-1) == {"temperature": 0.0}
    assert params(temperature=0) == {"temperature": 0.0}
    assert params(temperature=2) == {"temperature": 2.0}
    assert params(temperature=2.5) == {"temperature": 2.0}
    assert params(temperature="") == {} and params(temperature=None) == {}
    assert params(timeout=4) == {"timeout": 5}
    assert params(timeout=5) == {"timeout": 5}
    assert params(timeout=3600) == {"timeout": 3600}
    assert params(timeout=3601) == {"timeout": 3600}
    assert params(timeout="") == {} and params(timeout=None) == {}
    # Anthropic's current models take no temperature, and a local server takes no effort.
    assert params("anthropic", temperature=0.5, effort="high") == {"effort": "high"}
    assert params("openai", temperature=0.5, effort="max") == {"temperature": 0.5, "effort": "max"}
    assert params("openai-compatible", temperature=0.5, effort="high") == {"temperature": 0.5}
    assert params(effort="extreme") == {} and params(effort="") == {}
    assert clean_model({"provider": "openai", "model": "x", "params": None})["params"] == {}


def test_concurrency_is_kept_between_one_and_thirty_two():
    n = lambda value: clean_model({**LOCAL, "concurrency": value})["concurrency"]  # noqa: E731
    assert (n(-3), n(1), n(2), n(32), n(33), n("7")) == (1, 1, 2, 32, 32, 7)
    assert n(0) == 1 and n(None) == 1 and n("") == 1, "unset means the provider's default"
    assert clean_model({"provider": "anthropic", "model": "x", "concurrency": 0})["concurrency"] == 4


def test_a_price_may_be_zero_or_a_hundred_thousand():
    price = lambda value: clean_model({**LOCAL, "price_in": value, "price_out": value})  # noqa: E731
    assert (price(0)["price_in"], price(0)["price_out"]) == (0.0, 0.0)
    assert (price(100000)["price_in"], price(100000)["price_out"]) == (100000.0, 100000.0)
    assert (price("")["price_in"], price(None)["price_out"]) == (None, None)
    one = clean_model({**LOCAL, "price_in": 2, "price_out": ""})
    assert (one["price_in"], one["price_out"]) == (2.0, None), "each price is read on its own"


def test_a_provider_key_cannot_be_pointed_at_another_server():
    with pytest.raises(ValueError, match="OPENAI_API_KEY is only sent to api.openai.com"):
        clean_model({**LOCAL, "api_key_env": "OPENAI_API_KEY"})
    assert clean_model({"provider": "openai", "model": "x", "base_url": "https://api.openai.com/v1"})["base_url"] == "https://api.openai.com/v1"


def test_models_get_the_palette_in_order_and_reuse_a_freed_colour():
    db = Database(":memory:")
    made = [create_model(db, {**LOCAL, "model": f"m{i}"}) for i in range(3)]
    assert [m["color"] for m in made] == PALETTE[:3]
    assert create_model(db, {**LOCAL, "model": "own", "color": "#000000"})["color"] == "#000000"
    assert remove_model(db, made[1]["id"]) == "deleted"
    assert create_model(db, {**LOCAL, "model": "again"})["color"] == PALETTE[1]
    # An archived model gives its colour up too.
    db.execute("UPDATE models SET archived=1 WHERE id=?", (made[0]["id"],))
    assert create_model(db, {**LOCAL, "model": "third"})["color"] == PALETTE[0]
    # With every colour taken, the palette goes round again from the number of models so far.
    for i, colour in enumerate(PALETTE):
        create_model(db, {**LOCAL, "model": f"p{i}", "color": colour})
    count = db.scalar("SELECT COUNT(*) FROM models")
    assert create_model(db, {**LOCAL, "model": "last"})["color"] == PALETTE[count % len(PALETTE)]


def test_a_stored_model_is_read_back_whole(monkeypatch):
    monkeypatch.delenv("GATEWAY_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    db = Database(":memory:")
    made = create_model(db, {**LOCAL, "label": "Qwen", "api_key_env": "GATEWAY_API_KEY", "params": {"max_tokens": 256},
                             "concurrency": 2, "price_in": 0.1, "price_out": 0.2})
    created = made.pop("created_at")
    assert len(created) == 20 and created.endswith("Z")
    assert made == {
        "id": 1, "label": "Qwen", "provider": "openai-compatible", "base_url": "http://localhost:1234/v1", "model": "qwen3-8b",
        "api_key_env": "GATEWAY_API_KEY", "params": {"max_tokens": 256}, "concurrency": 2, "color": PALETTE[0],
        "archived": False, "price_in": 0.1, "price_out": 0.2, "key": {"env": "GATEWAY_API_KEY", "present": False},
    }
    monkeypatch.setenv("GATEWAY_API_KEY", "not-a-real-key")
    assert get_model(db, 1)["key"] == {"env": "GATEWAY_API_KEY", "present": True}
    assert get_model(db, 2) is None
    claude = create_model(db, {"provider": "anthropic", "model": "claude-haiku-5-5"})
    assert claude["key"] == {"env": "ANTHROPIC_API_KEY", "present": False}
    assert create_model(db, LOCAL)["key"] == {"env": None, "present": True}, "a local server needs no key"
    db.execute("UPDATE models SET params='' WHERE id=1")
    assert get_model(db, 1)["params"] == {}


def test_updating_a_model_keeps_what_was_not_sent():
    db = Database(":memory:")
    made = create_model(db, {**LOCAL, "label": "Qwen", "params": {"max_tokens": 256}, "concurrency": 2, "price_in": 0.1, "price_out": 0.2})
    changed = update_model(db, made["id"], {"label": "Qwen 8B", "price_out": 0.3, "color": ""})
    assert changed == {**made, "label": "Qwen 8B", "price_out": 0.3}, "an empty colour keeps the one it had"
    assert update_model(db, made["id"], {"color": "#abcdef"})["color"] == "#abcdef"
    moved = update_model(db, made["id"], {"base_url": "https://gw.example/v1", "model": "qwen3-14b", "api_key_env": "GATEWAY_API_KEY",
                                           "params": {"timeout": 30}, "concurrency": 5, "price_in": 1})
    assert (moved["base_url"], moved["model"], moved["api_key_env"], moved["params"], moved["concurrency"], moved["price_in"]) == (
        "https://gw.example/v1", "qwen3-14b", "GATEWAY_API_KEY", {"timeout": 30}, 5, 1.0,
    )
    switched = update_model(db, made["id"], {"provider": "openai", "base_url": "", "api_key_env": ""})
    assert (switched["provider"], switched["base_url"], switched["api_key_env"]) == ("openai", None, None)
    with pytest.raises(KeyError) as missing:
        update_model(db, 99, {"label": "nobody"})
    assert missing.value.args == (99,), "the error names the model that is not there"
    with pytest.raises(ValueError, match="model id is required"):
        update_model(db, made["id"], {"model": ""})


def test_listing_models_leaves_out_the_archived_ones_unless_asked():
    db, ids = tiny_workspace()
    assert [m["label"] for m in list_models(db)] == ["Alpha", "Beta"]
    spare = create_model(db, {**LOCAL, "label": "Spare"})["id"]
    # A model with results is archived so its runs stay whole; one with none is simply deleted.
    assert remove_model(db, ids["alpha"]) == "archived"
    assert remove_model(db, spare) == "deleted"
    assert [m["label"] for m in list_models(db)] == ["Beta"]
    listed = list_models(db, include_archived=True)
    assert [(m["label"], m["archived"]) for m in listed] == [("Alpha", True), ("Beta", False)]
    assert get_model(db, spare) is None and get_model(db, ids["alpha"])["archived"] is True
    assert remove_model(db, 99) == "deleted"


def test_a_suite_is_saved_under_its_own_id():
    db = Database(":memory:")
    assert save_suite(db, SUITE).id == "mini"
    row = db.one("SELECT * FROM suites")
    assert (row["id"], row["title"], row["description"], row["yaml"]) == ("mini", "Mini job", "Two graded tasks and one for the judges.", SUITE)
    assert row["created_at"] == row["updated_at"] and len(row["created_at"]) == 20
    db.execute("UPDATE suites SET created_at='2026-01-01T00:00:00Z', updated_at='2026-01-01T00:00:00Z'")
    edited = SUITE.replace("Mini job", "Mini job, edited").replace("Two graded tasks", "Still two graded tasks")
    assert save_suite(db, edited, expected_id="mini").title == "Mini job, edited"
    row = db.one("SELECT * FROM suites")
    assert (row["title"], row["description"], row["yaml"]) == ("Mini job, edited", "Still two graded tasks and one for the judges.", edited)
    assert row["created_at"] == "2026-01-01T00:00:00Z" and row["updated_at"] != "2026-01-01T00:00:00Z", "saved again, not created again"
    with pytest.raises(SuiteError) as refused:
        save_suite(db, SUITE, expected_id="other")
    assert refused.value.errors == ["id: the suite id is 'other'; rename by creating a new suite"]
    assert db.scalar("SELECT COUNT(*) FROM suites") == 1
    assert load_suite(db, "mini").title == "Mini job, edited" and load_suite(db, "other") is None


def test_a_suite_built_in_the_form_is_written_back_as_yaml():
    db = Database(":memory:")
    data = parse_suite(SUITE).model_dump()
    suite, text = save_suite_structured(db, data)
    assert suite == parse_suite(SUITE) and parse_suite(text) == suite
    assert db.scalar("SELECT yaml FROM suites WHERE id='mini'") == text
    with pytest.raises(SuiteError, match="the suite id is 'other'"):
        save_suite_structured(db, data, expected_id="other")
    assert save_suite_structured(db, {**data, "title": "Renamed"}, expected_id="mini")[0].title == "Renamed"


def test_the_suite_page_and_the_suite_list():
    db, ids = tiny_workspace()
    row = db.one("SELECT * FROM suites WHERE id='mini'")
    suite = parse_suite(SUITE)
    page = suite_payload(db, row)
    assert page == {
        "id": "mini", "title": "Mini job", "description": "Two graded tasks and one for the judges.", "version": 1,
        "yaml": SUITE, "suite": suite.model_dump(mode="json"),
        "hashes": {t.id: task_hash(suite, t) for t in suite.tasks}, "updated_at": row["updated_at"], "runs": 1,
    }
    assert set(page["hashes"]) == {"sum", "capital", "essay"} and len(set(page["hashes"].values())) == 3
    assert list_suites(db) == [{
        "id": "mini", "title": "Mini job", "description": "Two graded tasks and one for the judges.", "version": 1,
        "tasks": 3, "categories": {"maths": 1, "facts": 1, "writing": 1},
        "check_types": {"exact": 1, "contains": 1, "length": 1}, "updated_at": row["updated_at"], "runs": 1,
        "last_run": {"id": ids["first"], "created_at": "2026-01-02T03:00:00Z", "status": "done"},
    }]


def test_the_suite_list_is_in_title_order_and_counts_each_suites_own_runs():
    db, ids = tiny_workspace()
    twin = SUITE.replace("id: mini", "id: twin").replace("Mini job", "A twin").replace("category: facts", "category: maths")
    save_suite(db, twin.replace("{type: length, max: 3}", "{type: contains, expect: France}"))
    db.execute("INSERT INTO suites(id, title, yaml, created_at, updated_at) VALUES('broken', 'Broken', 'tasks: [', 'x', 'x')")
    later = create_run(db, "mini", [ids["alpha"]])
    a, b = list_suites(db)
    assert [a["id"], b["id"]] == ["twin", "mini"], "a suite whose text no longer parses is left out"
    assert (a["runs"], a["last_run"], a["categories"], a["check_types"]) == (0, None, {"maths": 2, "writing": 1}, {"exact": 1, "contains": 2})
    assert b["runs"] == 2 and b["last_run"]["id"] == later and b["last_run"]["status"] == "queued"
    assert suite_payload(db, db.one("SELECT * FROM suites WHERE id='twin'"))["runs"] == 0


def test_the_bundled_suites_are_installed_once_and_never_overwrite_an_edit():
    db = Database(":memory:")
    assert install_bundled_suites(db) == ["core-battery", "support-triage"]
    assert install_bundled_suites(db) == []
    db.execute("UPDATE suites SET title='Mine now' WHERE id='core-battery'")
    db.execute("DELETE FROM suites WHERE id='support-triage'")
    assert install_bundled_suites(db) == ["support-triage"]
    assert db.scalar("SELECT title FROM suites WHERE id='core-battery'") == "Mine now"
    assert load_suite(db, "support-triage").bar == 0.9
