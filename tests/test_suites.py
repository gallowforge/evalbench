from pathlib import Path

import pytest

from evalbench.suites import SuiteError, dump_suite, parse_suite, task_hash

ROOT = Path(__file__).resolve().parents[1]
CORE = (ROOT / "evalbench/data/suites/core-battery.yaml").read_text()
TEMPLATE = (ROOT / "examples/suite-template.yaml").read_text()


def test_core_battery_shape():
    suite = parse_suite(CORE)
    assert len(suite.tasks) == 20
    counts = {c: sum(t.category == c for t in suite.tasks) for c in suite.categories()}
    assert counts == {"reasoning": 7, "constraints": 7, "debugging": 6}
    assert all(t.checks for t in suite.tasks), "every battery task is graded automatically"
    assert [d.id for d in suite.rubric] == ["instruction_following", "correctness", "explanation", "concision"]


def test_template_uses_every_check_type():
    suite = parse_suite(TEMPLATE)
    used = {c.type for t in suite.tasks for c in t.checks}
    assert used == {"exact", "contains", "not_contains", "regex", "length", "json", "python"}


def test_dump_round_trips():
    for text in (CORE, TEMPLATE):
        suite = parse_suite(text)
        assert parse_suite(dump_suite(suite)) == suite


def test_hash_tracks_what_the_model_sees():
    suite = parse_suite(CORE)
    task = suite.tasks[0]
    original = task_hash(suite, task)
    assert task_hash(suite, task.model_copy(update={"title": "Renamed"})) == original
    assert task_hash(suite, task.model_copy(update={"prompt": task.prompt + " "})) != original
    assert task_hash(suite.model_copy(update={"system": "Be brief."}), task) != original


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("id: x\ntitle: X\ntasks: []", "tasks"),
        ("id: Bad Id\ntitle: X\ntasks: [{id: a, prompt: hi}]", "id: use lowercase"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi}, {id: a, prompt: yo}]", "used twice"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: exact}]}]", "tasks[0].checks[0]: 'exact' needs expect"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: regex, pattern: '('}]}]", "does not compile"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: length, min: 5, max: 2}]}]", "min is larger"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: python}]}]", "needs tests"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, oops: 1}]", "oops"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: json, field: reply}]}]", "'field' does not apply to 'json'"),
        ("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: length, max: 5, field: reply, extract: last_line}]}]", "leave extract unset"),
        ("id: x\n  title: [", "line"),
        ("- just\n- a list", "mapping"),
    ],
)
def test_errors_point_at_the_problem(text, message):
    with pytest.raises(SuiteError) as e:
        parse_suite(text)
    assert any(message in err for err in e.value.errors), e.value.errors


def test_numeric_expect_stays_text():
    suite = parse_suite("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: exact, expect: 36}]}]")
    assert suite.tasks[0].checks[0].expect == "36"


def test_an_error_names_the_place_and_says_what_is_wrong():
    def errors(text):
        with pytest.raises(SuiteError) as e:
            parse_suite(text)
        return e.value.errors

    assert errors("id: Bad Id\ntitle: X\ntasks: [{id: a, prompt: hi}]") == ["id: use lowercase letters, digits, '.', '_' or '-' (max 64)"]
    assert errors("id: x\ntitle: X\ntasks: [{id: a, prompt: hi}, {id: b, prompt: ' '}]") == ["tasks[1].prompt: prompt is empty"]
    assert errors("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, rubric: [{id: Bad, label: B}]}]") == [
        "tasks[0].rubric[0].id: use lowercase letters, digits, '.', '_' or '-'"
    ]
    # An error about the suite as a whole has no place to name.
    assert errors("id: x\ntitle: X\ntasks: [{id: a, prompt: hi}, {id: a, prompt: yo}]") == ["task id 'a' is used twice"]
    assert errors("id: x\ntitle: X\nrubric: [{id: a, label: A}, {id: a, label: B}]\ntasks: [{id: a, prompt: hi}]") == [
        "rubric dimension ids must be unique"
    ]
    assert errors("- just\n- a list") == ["a suite is a YAML mapping with id, title and tasks"]
    assert errors("id: x\n  title: [") == ["line 2: mapping values are not allowed here"]
    assert errors("\x00") == ["not valid YAML"], "an error the parser gives no words or line for"


def test_every_error_is_reported_and_the_message_joins_them():
    with pytest.raises(SuiteError) as e:
        parse_suite("id: Bad Id\ntitle: X\ntasks: [{id: a, prompt: ''}]")
    assert e.value.errors == ["id: use lowercase letters, digits, '.', '_' or '-' (max 64)", "tasks[0].prompt: prompt is empty"]
    assert str(e.value) == "id: use lowercase letters, digits, '.', '_' or '-' (max 64); tasks[0].prompt: prompt is empty"
    assert SuiteError(["one"]).errors == ["one"] and str(SuiteError(["one", "two"])) == "one; two"


def test_what_each_kind_of_check_needs():
    def refused(**fields):
        with pytest.raises(SuiteError) as e:
            parse_suite(dump_one(fields))
        return e.value.errors[0].removeprefix("tasks[0].checks[0]: ")

    def dump_one(fields):
        import yaml

        return yaml.safe_dump({"id": "x", "title": "X", "tasks": [{"id": "a", "prompt": "hi", "checks": [fields]}]})

    for kind in ("exact", "contains", "not_contains"):
        assert refused(type=kind) == f"'{kind}' needs expect"
        assert refused(type=kind, expect="") == f"'{kind}' needs expect"
        assert refused(type=kind, expect=[]) == f"'{kind}' needs expect"
    assert refused(type="regex") == "'regex' needs pattern"
    assert refused(type="regex", pattern="x", flags="ix") == "regex flags may only contain i, m and s"
    assert refused(type="regex", pattern="(").startswith("pattern does not compile: ")
    assert refused(type="length") == "'length' needs min, max or both"
    assert refused(type="length", min=5, max=4) == "min is larger than max"
    assert refused(type="python") == "'python' needs tests"
    assert refused(type="python", tests="  \n ") == "'python' needs tests"
    assert refused(type="json", field="reply") == "'field' does not apply to 'json' checks"
    assert refused(type="python", tests="assert True", field="reply") == "'field' does not apply to 'python' checks"
    assert refused(type="exact", expect="x", field="reply", extract="full") == "'field' reads the answer as JSON: leave extract unset"
    ok = lambda **fields: parse_suite(dump_one(fields)).tasks[0].checks[0]  # noqa: E731
    assert ok(type="regex", pattern="x", flags="ims").flags == "ims"
    assert ok(type="length", min=4, max=4).min == 4 and ok(type="length", min=0).max is None and ok(type="length", max=0).max == 0
    assert ok(type="exact", expect="x", field="reply", extract="json").extract == "json"
    assert ok(type="exact", expect="x", field="reply").extract is None
    assert ok(type="json").required is None and ok(type="python", tests="assert True").timeout == 5.0


def test_yaml_values_that_are_not_text_are_compared_as_text():
    expect = lambda value: parse_suite(  # noqa: E731
        f"id: x\ntitle: X\ntasks: [{{id: a, prompt: hi, checks: [{{type: exact, expect: {value}}}]}}]"
    ).tasks[0].checks[0].expect
    assert expect("4.5") == "4.5" and expect("-7") == "-7"
    assert expect("true") == "true" and expect("false") == "false", "YAML's booleans, as a model would write them"
    assert expect("[1, two, 3.5, yes]") == ["1", "two", "3.5", "True"]
    assert expect("plain") == "plain"


def test_a_check_is_named_after_its_kind_unless_it_has_a_label():
    from evalbench.suites import Check

    titles = {
        "exact": "Exact answer", "contains": "Contains", "not_contains": "Avoids", "regex": "Pattern",
        "length": "Length (words)", "json": "Valid JSON", "python": "Python tests",
    }
    needs = {"exact": {"expect": "x"}, "contains": {"expect": "x"}, "not_contains": {"expect": "x"}, "regex": {"pattern": "x"},
             "length": {"max": 3}, "json": {}, "python": {"tests": "assert True"}}
    for kind, title in titles.items():
        assert Check(type=kind, **needs[kind]).title() == title
        assert Check(type=kind, label="My own name", **needs[kind]).title() == "My own name"
    assert Check(type="length", max=3, unit="sentences").title() == "Length (sentences)"
    assert Check(type="contains", expect="x", field="reply").title() == "Contains in reply"
    assert Check(type="contains", expect="x", field="reply", label="Says x").title() == "Says x"


def test_a_suite_answers_questions_about_its_tasks():
    suite = parse_suite(
        "id: x\ntitle: X\nsystem: Suite voice.\n"
        "rubric: [{id: tone, label: Tone}]\n"
        "tasks:\n"
        "  - {id: a, prompt: hi, category: one}\n"
        "  - {id: b, prompt: hi, category: two, system: Task voice., rubric: [{id: fit, label: Fit}]}\n"
        "  - {id: c, prompt: hi, category: one, system: ''}\n"
    )
    a, b, c = suite.tasks
    assert suite.task("b") is b and suite.task("z") is None
    assert suite.categories() == ["one", "two"]
    assert (suite.system_for(a), suite.system_for(b), suite.system_for(c)) == ("Suite voice.", "Task voice.", "")
    assert [d.id for d in suite.rubric_for(a)] == ["tone"] and [d.id for d in suite.rubric_for(b)] == ["fit"]
    assert task_hash(suite, a) != task_hash(suite, c), "an empty system prompt is not the suite's"
    assert len(task_hash(suite, a)) == 16 and task_hash(suite, a) == task_hash(parse_suite(dump_suite(suite)), a)
    graded = parse_suite("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: exact, expect: 4}]}]")
    regraded = parse_suite("id: x\ntitle: X\ntasks: [{id: a, prompt: hi, checks: [{type: exact, expect: 5}]}]")
    assert task_hash(graded, graded.tasks[0]) != task_hash(regraded, regraded.tasks[0]), "a changed check is a changed task"


def test_a_suite_is_written_back_as_readable_yaml():
    text = (
        "tasks:\n"
        "  - prompt: |\n"
        "      First line.   \n"
        "      Second line, with café and a long tail that runs well past eighty characters so nothing may wrap it.\n"
        "    id: a\n"
        "    checks:\n"
        "      - {type: length, max: 3, weight: 2}\n"
        "      - {type: exact, expect: 36, case_sensitive: false}\n"
        "    title: First\n"
        "  - {prompt: \"no newline at the end\\nof this one\", id: b}\n"
        "system: Be brief.\n"
        "bar: 0.8\n"
        "version: 3\n"
        "description: A job.\n"
        "title: Written back\n"
        "id: back\n"
    )
    assert dump_suite(parse_suite(text)) == (
        "id: back\n"
        "title: Written back\n"
        "description: A job.\n"
        "version: 3\n"
        "bar: 0.8\n"
        "system: Be brief.\n"
        "tasks:\n"
        "- id: a\n"
        "  title: First\n"
        "  prompt: |\n"
        "    First line.\n"
        "    Second line, with café and a long tail that runs well past eighty characters so nothing may wrap it.\n"
        "  checks:\n"
        "  - type: length\n"
        "    weight: 2.0\n"
        "    max: 3\n"
        "  - type: exact\n"
        "    expect: '36'\n"
        "- id: b\n"
        "  prompt: |-\n"
        "    no newline at the end\n"
        "    of this one\n"
    )


def test_the_rubric_is_written_only_when_it_is_the_suites_own():
    from evalbench.suites import DEFAULT_RUBRIC

    plain = parse_suite("id: x\ntitle: X\ntasks: [{id: a, prompt: hi}]")
    assert plain.rubric == DEFAULT_RUBRIC and [d.id for d in DEFAULT_RUBRIC] == [
        "instruction_following", "correctness", "helpfulness", "clarity", "safety",
    ]
    assert dump_suite(plain) == "id: x\ntitle: X\ntasks:\n- id: a\n  prompt: hi\n"
    own = parse_suite("id: x\ntitle: X\nrubric: [{id: tone, label: Tone, description: How it sounds.}]\ntasks: [{id: a, prompt: hi}]")
    assert dump_suite(own) == (
        "id: x\ntitle: X\nrubric:\n- id: tone\n  label: Tone\n  description: How it sounds.\ntasks:\n- id: a\n  prompt: hi\n"
    )


def test_a_long_line_is_written_on_one_line():
    prompt = "Summarise the message below in two sentences, " + "and keep every number exactly as it is written, " * 3 + "please."
    assert len(prompt) > 160
    text = dump_suite(parse_suite(f"id: x\ntitle: X\ntasks:\n  - id: a\n    prompt: '{prompt}'\n"))
    assert text == f"id: x\ntitle: X\ntasks:\n- id: a\n  prompt: {prompt}\n"


def test_a_fingerprint_stored_by_an_earlier_run_still_matches():
    # Runs keep the fingerprint of every task. If the recipe changed, every task of every stored
    # run would read as edited, so these three values must not move.
    from tests.workspace import SUITE

    suite = parse_suite(SUITE)
    assert {t.id: task_hash(suite, t) for t in suite.tasks} == {
        "sum": "945179c0e5ec8c55", "capital": "610f1e5fbccb2c90", "essay": "a2e84e3edad12515",
    }
