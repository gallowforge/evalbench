import asyncio
from pathlib import Path

import pytest
import yaml

from evalbench.checks import count, extract, grade, run_check, visible_answer
from evalbench.sandbox import Sandbox
from evalbench.suites import Check, Task, parse_suite

ROOT = Path(__file__).resolve().parents[1]
SUITE = parse_suite((ROOT / "evalbench/data/suites/core-battery.yaml").read_text())
ANSWERS = yaml.safe_load((ROOT / "evalbench/data/demo/answers.yaml").read_text())
SANDBOX = Sandbox(allow_local=True)


def check(text: str, **fields) -> tuple[bool, str]:
    result = asyncio.run(run_check(Check(**fields), text, SANDBOX))
    return result.passed, result.detail


def test_a_text_check_can_grade_one_field_of_a_json_answer():
    answer = 'Here you go:\n```json\n{"category": "billing", "reply": "Sorry about that. I have sent the invoice again.", "meta": {"lang": "en"}}\n```'
    assert check(answer, type="length", field="reply", max=10) == (True, "9 words (max 10)")
    assert check(answer, type="length", field="reply", max=5) == (False, "9 words (max 5)")
    assert check(answer, type="not_contains", field="reply", expect=["refund"]) == (True, "none present")
    # the same phrase elsewhere in the answer does not count: only the field is read
    assert check(answer, type="not_contains", field="reply", expect=["billing"]) == (True, "none present")
    assert check(answer, type="contains", field="reply", expect="invoice")[0]
    assert check(answer, type="exact", field="category", expect="Billing")[0]
    assert check(answer, type="exact", field="meta.lang", expect="en")[0]
    assert check(answer, type="regex", field="reply", pattern=r"^Sorry")[0]
    # a field that is not there fails the check and says so, whatever the rule
    assert check(answer, type="not_contains", field="note", expect="x") == (False, 'no "note" field in the answer')
    assert check(answer, type="exact", field="meta.tone", expect="x") == (False, 'no "meta.tone" field in the answer')
    assert check("I cannot help with that.", type="length", field="reply", max=5) == (False, "the answer is not JSON")
    # numbers and other values are compared as their JSON text
    assert check('{"score": 4, "tags": ["a"]}', type="exact", field="score", expect="4")[0]
    assert check('{"score": 4, "tags": ["a"]}', type="contains", field="tags", expect='"a"')[0]
    assert Check(type="length", field="reply", max=5).title() == "Length (words) in reply"


def test_extract_modes():
    text = "Working...\n\n**Answer:** 7/15."
    assert extract(text, "final_answer") == "7/15"
    assert extract("Some steps\n\\boxed{42}\nmore", "final_answer") == "42"
    assert extract("first\nsecond\n\n", "last_line") == "second"
    assert extract("intro\n```js\nx\n```\n```python\ny = 1\n```", "code") == "y = 1\n"
    assert extract('Sure: {"a": [1, 2]} done', "json") == '{"a": [1, 2]}'
    assert visible_answer("<think>hmm</think>\nHello") == "Hello"


def test_exact_normalises_and_compares_numbers():
    assert check("Answer: monday", type="exact", expect="Monday", extract="final_answer")[0]
    assert check("Answer: 4.50 hours", type="exact", expect="4.5", extract="final_answer")[0]
    assert check("Answer: 1,000", type="exact", expect="1000", extract="final_answer")[0]
    ok, detail = check("Answer: 24", type="exact", expect="36", extract="final_answer")
    assert not ok and detail == 'expected "36", got "24"'
    assert not check("MONDAY", type="exact", expect="Monday", case_sensitive=True)[0]
    assert not check("3 + 4 = 7", type="exact", expect="3")[0], "a number inside working is not the answer"


def test_regex_full_negate_and_flags():
    assert check("[2, 3, 5]", type="regex", pattern=r"\[2, 3, 5\]", fullmatch=True)[0]
    assert not check("Primes: [2, 3, 5]", type="regex", pattern=r"\[2, 3, 5\]", fullmatch=True)[0]
    ok, detail = check("A very calm sea", type="regex", pattern=r"\bvery\b", flags="i", negate=True)
    assert not ok and 'found "very"' in detail
    assert check("line one\nline two", type="regex", pattern=r"^line two$", flags="m")[0]


def test_contains_and_not_contains():
    assert check("Tokyo, Japan", type="contains", expect=["tokyo", "japan"])[0]
    assert not check("Tokyo", type="contains", expect=["tokyo", "japan"])[0]
    assert check("Kyoto", type="contains", expect=["tokyo", "kyoto"], mode="any")[0]
    ok, detail = check("```json\n{}\n```", type="not_contains", expect="```")
    assert not ok and "contains" in detail


def test_length_units():
    assert count("One. Two! Three?", "sentences") == 3
    assert count("a\n\nb\n", "lines") == 2
    assert count("  four words right here ", "words") == 4
    ok, detail = check("one two three four five", type="length", unit="words", max=4)
    assert not ok and detail == "5 words (max 4)"
    assert check("one two", type="length", unit="words", min=1, max=4)[0]


def test_json_check_reads_the_first_json_value_by_default():
    fenced = '```json\n{"city": "Tokyo"}\n```'
    assert check(fenced, type="json", equals={"city": "Tokyo"})[0]
    assert not check(fenced, type="json", extract="full")[0], "extract: full demands JSON only"


def test_json_check():
    assert check('{"city": "tokyo", "n": 1}', type="json", required=["city"], equals={"city": "Tokyo"})[0]
    ok, detail = check('{"city": "Osaka"}', type="json", equals={"city": "Tokyo"})
    assert not ok and "expected" in detail
    ok, detail = check("not json", type="json")
    assert not ok and "not valid JSON" in detail


def test_python_check_runs_tests_in_the_sandbox():
    passing = "```python\ndef add(a, b):\n    return a + b\n```"
    failing = "```python\ndef add(a, b):\n    return a - b\n```"
    tests = "assert add(2, 3) == 5, 'add(2, 3) should be 5'"
    assert check(passing, type="python", tests=tests)[0]
    ok, detail = check(failing, type="python", tests=tests)
    assert not ok and "AssertionError: add(2, 3) should be 5" in detail
    ok, detail = check("```python\nwhile True: pass\n```", type="python", tests="pass", timeout=1)
    assert not ok and "timed out" in detail


def test_python_check_cannot_be_faked_by_exiting_early():
    tests = "assert add(2, 3) == 5"
    for exit_call in ("import sys\nsys.exit(0)", "raise SystemExit", "import os\nos._exit(0)"):
        answer = "```python\ndef add(a, b):\n    return a - b\n" + exit_call + "\n```"
        ok, detail = check(answer, type="python", tests=tests)
        assert not ok, f"{exit_call!r} passed: {detail}"


def test_code_extract_prefers_the_solution_over_a_usage_example():
    answer = "Use it like `x`:\n```python\nprint(add(1, 2))\n```\nHere is the fix:\n```python\ndef add(a, b):\n    return a + b\n```"
    assert check(answer, type="python", tests="assert add(2, 3) == 5")[0]


def test_no_sandbox_means_an_error_not_a_failure():
    from evalbench.sandbox import SandboxUnavailable

    task = Task(id="t", prompt="p", checks=[Check(type="python", tests="assert True")])
    with pytest.raises(SandboxUnavailable):
        asyncio.run(grade(task, "x = 1", Sandbox()))


def test_grade_weights_and_unscored_tasks():
    task = Task(id="t", prompt="p", checks=[
        Check(type="contains", expect="a", weight=3),
        Check(type="contains", expect="zzz", weight=1),
    ])
    checks, score, passed = asyncio.run(grade(task, "a b c", SANDBOX))
    assert score == 0.75 and passed is False and len(checks) == 2
    assert asyncio.run(grade(Task(id="u", prompt="p"), "x", SANDBOX)) == ([], None, None)


@pytest.mark.parametrize("task", SUITE.tasks, ids=lambda t: t.id)
def test_demo_answers_grade_as_labelled(task):
    """Strong and correct-but-thin answers pass every check; weak or wrong ones fail at least one.
    This keeps the battery, the check engine and the demo data honest with each other."""
    for variant in ANSWERS[task.id]:
        _, _, passed = asyncio.run(grade(task, variant["text"], SANDBOX))
        assert passed == (variant["q"] >= 2), f"{task.id}/{variant['id']} graded {passed}"


def test_there_are_seven_check_types_and_each_can_pass_and_fail():
    """The README says seven kinds of automatic check. These are the seven, one pass and one
    fail each, so the count cannot drift from what the engine runs."""
    from typing import get_args

    from evalbench.suites import CheckType

    cases = {
        "exact": (dict(expect="36"), "Answer: 36", "Answer: 24", "final_answer"),
        "contains": (dict(expect=["invoice", "sent"]), "The invoice was sent.", "The invoice is lost.", None),
        "not_contains": (dict(expect=["refund"]), "Our billing team will review it.", "Your refund is approved.", None),
        "regex": (dict(pattern=r"^- .+$", flags="m"), "- one bullet", "no bullet", None),
        "length": (dict(max=5, unit="words"), "Five words at the most", "This one runs to seven words", None),
        "json": (dict(required=["category"], equals={"urgency": "high"}), '{"category": "bug", "urgency": "high"}', '{"category": "bug", "urgency": "low"}', None),
        "python": (dict(tests="assert double(4) == 8"), "```python\ndef double(x):\n    return x * 2\n```", "```python\ndef double(x):\n    return x + 2\n```", None),
    }
    assert set(get_args(CheckType)) == set(cases) and len(cases) == 7
    for kind, (fields, good, bad, how) in cases.items():
        extra = {"extract": how} if how else {}
        assert check(good, type=kind, **fields, **extra)[0], kind
        assert not check(bad, type=kind, **fields, **extra)[0], kind


# ---------- each rule, one case at a time ----------


def test_reasoning_blocks_are_removed_before_anything_is_graded():
    assert visible_answer(None) == "" and visible_answer("  plain  ") == "plain"
    assert visible_answer("<THINK>\nline one\nline two\n</Think>\n\nThe answer") == "The answer"
    assert visible_answer("<think>a</think>One <think>b</think>two") == "One two"
    assert visible_answer("<think>never closed") == "<think>never closed"
    assert extract("<think>Answer: 1</think>Answer: 2", "final_answer") == "2"


def test_the_last_line_loses_its_wrapping():
    assert extract("work\n\n**`\"42\"`**\n\n", "last_line") == "42", "bold, code and quotes, in any nesting"
    assert extract("so\n`x = 1`", "last_line") == "x = 1" and extract('so\n"quoted"', "last_line") == "quoted"
    assert extract("so\n**bold**", "last_line") == "bold" and extract("so\n  spaced  ", "last_line") == "spaced"
    assert extract("so\nIt is 12. ", "last_line") == "It is 12" and extract("so\n12...", "last_line") == "12"
    assert extract("so\n**a** and **b**", "last_line") == "a** and **b", "wrapping is the whole line or nothing"
    assert extract("so\n`a` or `b`", "last_line") == "`a` or `b`"
    assert extract('so\n""""deep""""', "last_line") == '"deep"', "three layers come off, not more"
    assert extract("", "last_line") == "" and extract(" \n \n", "last_line") == ""
    assert extract("only", "last_line") == "only"
    assert extract("  kept as it is.  \n", "full") == "kept as it is."


def test_the_final_answer_is_found_however_it_is_dressed():
    for text in ("Answer: 12", "answer: 12", "Final answer: 12.", "FINAL ANSWER = 12", "**Answer:** 12", "> Answer: **12**",
                 "## Answer: 12", "- Answer：12", "_Final  answer_: `12`", "Answer: 3\nthen\nAnswer: 12", "  Answer :  12  "):
        assert extract(text, "final_answer") == "12", text
    assert extract("Answer: 3\n\\boxed{12}\nAnswer: 4", "final_answer") == "12", "a boxed answer wins"
    assert extract("* Answer: *12*", "final_answer") == "12", "a bullet is not emphasis"
    assert extract("Answer: 2**10", "final_answer") == "2**10" and extract("Answer: __init__", "final_answer") == "__init__"
    assert extract("Answer: my_var_", "final_answer") == "my_var_" and extract("Answer: a * b", "final_answer") == "a * b"
    assert extract("\\boxed{1} and \\boxed{ 12 }", "final_answer") == "12", "the last box"
    assert extract("The answer is 12\nSo there.", "final_answer") == "So there", "no marker: the last line"
    assert extract("An answer: 12\nlast", "final_answer") == "last", "the marker starts its line"
    assert extract("Answer:\n12", "final_answer") == "12"


@pytest.mark.parametrize(
    "line",
    [
        "Answer: **Monday**", "**Answer: Monday**", "**Answer:** Monday", "**Answer:** **Monday**", "**Answer:**Monday",
        "**Answer**: Monday", "Answer: *Monday*", "*Answer:* Monday", "_Answer: Monday_", "_Answer:_ Monday",
        "Answer: **Monday**.", "**Answer: Monday.**", "> **Final answer:** `Monday`", "- **Answer:** *Monday*",
    ],
)
def test_an_answer_in_bold_or_italics_is_still_the_answer(line):
    """A model that puts its answer in bold has still given it. `Answer: **Monday**` used to be
    read as `Monday**` and graded wrong."""
    assert extract("Nine days is a week and two days.\n\n" + line, "final_answer") == "Monday"
    assert check(line, type="exact", expect="Monday", extract="final_answer") == (True, 'matched "Monday"')


def test_code_is_the_largest_python_block_or_failing_that_the_largest_block():
    assert extract("no fence at all", "code") == "no fence at all"
    assert extract("```\nshort\n```\n```\nmuch longer\n```", "code") == "much longer\n"
    assert extract("```js\nconsole.log('a much longer block')\n```\n```py\nx = 1\n```", "code") == "x = 1\n"
    assert extract("```Python3\nx = 1\n```\n```PY\nlonger = 2\n```", "code") == "longer = 2\n"
    assert extract("```python title=fix.py\nx = 1\n```", "code") == "x = 1\n", "words after the language are ignored"
    assert extract("```  python\nx = 1\n```", "code") == "x = 1\n"
    assert extract("```c++\nint x;\n```", "code") == "int x;\n"
    assert extract("<think>```python\nold = 1\n```</think>```python\nx = 1\n```", "code") == "x = 1\n"


def test_json_is_the_first_value_that_parses():
    assert extract('{broken} then {"a": 1} then {"b": 2}', "json") == '{"a": 1}'
    assert extract("list: [1, 2, 3] done", "json") == "[1, 2, 3]"
    assert extract('[ {"a":   "é"} ]', "json") == '[{"a": "\\u00e9"}]', "re-serialised, so spacing does not matter"
    assert extract("no value here", "json") == "no value here" and extract("{ nor here", "json") == "{ nor here"
    with pytest.raises(ValueError, match="unknown extract mode 'bogus'"):
        extract("x", "bogus")


def test_reading_one_field_of_a_json_answer():
    from evalbench.checks import field_value

    answer = ' {"reply": "Hi", "n": 4, "ok": true, "none": null, "tags": ["a", 1], "customer": {"name": "Ana", "plan": {"tier": 2}}} '
    assert field_value(answer, "reply") == ("Hi", "")
    assert field_value(answer, "n") == ("4", "") and field_value(answer, "ok") == ("true", "")
    assert field_value(answer, "none") == ("", ""), "null reads as empty text"
    assert field_value(answer, "tags") == ('["a", 1]', "")
    assert field_value(answer, "customer.name") == ("Ana", "") and field_value(answer, "customer.plan.tier") == ("2", "")
    assert field_value(answer, "customer") == ('{"name": "Ana", "plan": {"tier": 2}}', "")
    assert field_value(answer, "missing") == (None, 'no "missing" field in the answer')
    assert field_value(answer, "reply.length") == (None, 'no "reply.length" field in the answer'), "text has no fields"
    assert field_value(answer, "customer.age") == (None, 'no "customer.age" field in the answer')
    assert field_value("[1, 2]", "0") == (None, 'no "0" field in the answer')
    assert field_value("not json", "reply") == (None, "the answer is not JSON")
    assert check('{"reply": null}', type="length", field="reply", max=0) == (True, "0 words (max 0)")


def test_exact_says_what_matched_or_what_it_got():
    assert check("  The   Answer.  ", type="exact", expect="the answer") == (True, 'matched "the answer"')
    assert check("Done!", type="exact", expect="done") == (True, 'matched "done"')
    assert check("**Done**", type="exact", expect='"done"') == (True, 'matched ""done""')
    assert check("blue", type="exact", expect=["red", "Blue"]) == (True, 'matched "Blue"')
    assert check("green", type="exact", expect=["red", "blue"]) == (False, 'expected "red", got "green"')
    assert check("", type="exact", expect="x") == (False, 'expected "x", got "nothing"')
    assert check("a\n b", type="exact", expect="a b") == (True, 'matched "a b"')
    assert check("x" * 70, type="exact", expect="y" * 70) == (False, f'expected "{"y" * 59}…", got "{"x" * 59}…"')
    assert check("x" * 60, type="exact", expect="y" * 60) == (False, f'expected "{"y" * 60}", got "{"x" * 60}"')
    assert check("Done", type="exact", expect="done", case_sensitive=True) == (False, 'expected "done", got "Done"')
    assert check("STRASSE", type="exact", expect="straße")[0], "case is folded, not just lowered"


def test_exact_compares_a_lone_number_by_value():
    assert check("4.50 hours", type="exact", expect="4.5") == (True, "matched 4.5")
    assert check("about 1,234,567 people", type="exact", expect="1234567") == (True, "matched 1234567")
    assert check("-3", type="exact", expect="-3.0")[0] and check("+3 degrees", type="exact", expect="3")[0]
    assert check("7/15 of them", type="exact", expect="7/15")[0] and check("0.5", type="exact", expect="1/2")[0]
    assert check("1/2", type="exact", expect="0.5")[0] and check("2/4", type="exact", expect="1/2")[0]
    assert not check("4.51 hours", type="exact", expect="4.5")[0]
    assert not check("4.5 and 4.5", type="exact", expect="4.5")[0], "two numbers: which one is the answer?"
    assert not check("four", type="exact", expect="4")[0] and not check("4", type="exact", expect="four")[0]
    assert not check("1/0", type="exact", expect="5")[0] and not check("5", type="exact", expect="1/0")[0]
    assert check("1000000.0000001", type="exact", expect="1000000")[0], "equal to nine significant figures"
    assert not check("1000000.01", type="exact", expect="1000000")[0]
    assert check("0.0000000001", type="exact", expect="0")[0] and not check("0.00000001", type="exact", expect="0")[0]
    assert check("1000000001", type="exact", expect="1000000000")[0] and not check("1000000002", type="exact", expect="1000000000")[0]
    assert check("it is 12", type="exact", expect=["11", "12"]) == (True, "matched 12")


def test_contains_and_avoids_say_which_phrase():
    assert check("Tokyo, Japan", type="contains", expect=["tokyo", "JAPAN"]) == (True, "all present")
    assert check("Tokyo", type="contains", expect=["tokyo", "japan", "asia"]) == (False, 'missing "japan"')
    assert check("Tokyo", type="contains", expect=["kyoto", "tokyo"], mode="any") == (True, 'found "tokyo"')
    assert check("Osaka", type="contains", expect=["kyoto", "tokyo"], mode="any") == (False, "none of the phrases found")
    assert check("Tokyo", type="contains", expect="tokyo", case_sensitive=True) == (False, 'missing "tokyo"')
    assert check("Tokyo", type="contains", expect="Tokyo", case_sensitive=True) == (True, "all present")
    assert check("Tokyo", type="not_contains", expect=["kyoto", "osaka"]) == (True, "none present")
    assert check("in TOKYO now", type="not_contains", expect=["kyoto", "tokyo"]) == (False, 'contains "tokyo"')
    assert check("in TOKYO now", type="not_contains", expect="tokyo", case_sensitive=True) == (True, "none present")
    assert check("STRASSE", type="contains", expect="straße")[0]
    long = "a phrase that is a good deal longer than forty characters"
    assert check(long, type="not_contains", expect=long) == (False, f'contains "{long[:39]}…"')
    assert check("x", type="contains", expect=long) == (False, f'missing "{long[:39]}…"')
    assert check(long, type="contains", expect=long, mode="any") == (True, f'found "{long[:39]}…"')


def test_patterns_search_match_whole_or_forbid():
    assert check("Order A-17 shipped", type="regex", pattern=r"[A-Z]-\d+") == (True, 'found "A-17"')
    assert check("Order shipped", type="regex", pattern=r"[A-Z]-\d+") == (False, "pattern not found")
    assert check("  A-17\n", type="regex", pattern=r"[A-Z]-\d+", fullmatch=True) == (True, "whole answer matches")
    assert check("A-17!", type="regex", pattern=r"[A-Z]-\d+", fullmatch=True) == (False, "answer does not match the pattern")
    assert check("calm sea", type="regex", pattern="very", negate=True) == (True, "not present")
    assert check("a VERY calm sea", type="regex", pattern="very", negate=True, flags="i") == (False, 'found "VERY"')
    assert check("a VERY calm sea", type="regex", pattern="very", negate=True) == (True, "not present")
    assert check("very", type="regex", pattern="very", negate=True, fullmatch=True) == (False, 'found "very"')
    assert check("very calm", type="regex", pattern="very", negate=True, fullmatch=True) == (True, "not present")
    assert check("a\nb", type="regex", pattern="a.b", flags="s")[0] and not check("a\nb", type="regex", pattern="a.b")[0]
    assert check("x\nEND", type="regex", pattern="^end$", flags="mi")[0] and not check("x\nEND", type="regex", pattern="^end$", flags="i")[0]
    assert not check("x\nEND", type="regex", pattern="^end$", flags="m")[0]
    assert check("A\nb", type="regex", pattern="^a.B$", flags="ims", fullmatch=True)[0]
    found = "f" * 50
    assert check(found, type="regex", pattern="f+") == (True, f'found "{"f" * 39}…"')
    assert check(found, type="regex", pattern="f+", negate=True) == (False, f'found "{"f" * 39}…"')


def test_counting_words_characters_lines_and_sentences():
    assert [count("  one two\nthree  ", unit) for unit in ("words", "chars", "lines", "sentences")] == [3, 13, 2, 1]
    assert count("", "words") == 0 and count("", "lines") == 0 and count("", "sentences") == 0 and count("  ", "chars") == 0
    assert count("One. Two!  Three?\nFour", "sentences") == 4 and count("No full stop", "sentences") == 1
    assert count("Version 2.5 is out. It works.", "sentences") == 2, "a full stop inside a number ends nothing"
    assert count("a\n\n \nb\nc", "lines") == 3


def test_length_says_the_count_and_the_limits():
    assert check("one two three", type="length", min=3, max=3) == (True, "3 words (min 3, max 3)")
    assert check("one two three", type="length", min=4) == (False, "3 words (min 4)")
    assert check("one two three", type="length", max=2) == (False, "3 words (max 2)")
    assert check("one two three", type="length", min=1) == (True, "3 words (min 1)")
    assert check("one", type="length", max=1) == (True, "1 word (max 1)")
    assert check("one", type="length", min=2, max=5) == (False, "1 word (min 2)")
    assert check("", type="length", min=0, max=0) == (True, "0 words (min 0, max 0)")
    assert check("a", type="length", unit="chars", max=1) == (True, "1 char (max 1)")
    assert check("ab", type="length", unit="chars", max=1) == (False, "2 chars (max 1)")
    assert check("a\nb", type="length", unit="lines", min=2, max=2) == (True, "2 lines (min 2, max 2)")
    assert check("a", type="length", unit="lines", max=1) == (True, "1 line (max 1)")
    assert check("One. Two.", type="length", unit="sentences", max=1) == (False, "2 sentences (max 1)")
    assert check("One.", type="length", unit="sentences", max=1) == (True, "1 sentence (max 1)")


def test_json_says_what_is_wrong_with_the_answer():
    assert check('{"a": 1}', type="json") == (True, "valid JSON")
    assert check("[1, 2]", type="json") == (True, "valid JSON")
    assert check('{"a": 1,}', type="json", extract="full")[1].startswith("not valid JSON (")
    assert check("{\n\n oops", type="json", extract="full") == (False, "not valid JSON (Expecting property name enclosed in double quotes at line 3)")
    assert check("[1, 2]", type="json", required=["a"]) == (False, "expected a JSON object")
    assert check("[1, 2]", type="json", equals={"a": 1}) == (False, "expected a JSON object")
    assert check('{"a": 1, "b": 2}', type="json", required=["a", "b"]) == (True, "valid JSON with the expected fields")
    assert check('{"a": 1}', type="json", required=["a", "b", "c"]) == (False, "missing key 'b'")
    assert check('{"a": 1}', type="json", equals={"a": 1}) == (True, "valid JSON with the expected fields")
    assert check('{"a": 1}', type="json", equals={"a": 2}) == (False, "a is 1, expected 2")
    assert check('{"a": 1}', type="json", equals={"b": "x"}) == (False, 'b is null, expected "x"')
    assert check('{"a": "High"}', type="json", equals={"a": "high"}) == (True, "valid JSON with the expected fields")
    assert check('{"a": "High"}', type="json", equals={"a": "high"}, case_sensitive=True) == (False, 'a is "High", expected "high"')
    assert check('{"a": "1"}', type="json", equals={"a": 1}) == (False, 'a is "1", expected 1'), "text is not a number"
    assert check('{"a": [1, {"b": null}]}', type="json", equals={"a": [1, {"b": None}]})[0]
    assert check('{"a": 1, "b": 2}', type="json", required=["a"], equals={"b": 3}) == (False, "b is 2, expected 3")
    assert check('{"a": 1, "b": 2}', type="json", required=["z"], equals={"b": 3}) == (False, "missing key 'z'")
    assert check('  {"a": 1}  ', type="json", extract="full", required=[]) == (True, "valid JSON")


class Scripted:
    """A sandbox that returns what it is told to, and keeps the program it was handed."""

    can_run = True

    def __init__(self, **result):
        from types import SimpleNamespace

        self.result = SimpleNamespace(**{"ok": True, "timed_out": False, "killed": False, "stdout": "", "stderr": "",
                                         "exit_code": 0, "duration_ms": 12, **result})
        self.program = self.timeout = None
        self.echo = "stdout" not in result

    async def run(self, program, timeout=5.0):
        self.program, self.timeout = program, timeout
        if self.echo:  # behave like a run in which every test passed: print the marker
            self.result.stdout = "noise\n" + program.rstrip().rsplit("print(", 1)[1].rstrip(")").strip("'") + "\n"
        return self.result


def python_check(sandbox, answer="```python\nx = 1\n```", **fields):
    result = asyncio.run(run_check(Check(type="python", tests="assert x == 1", **fields), answer, sandbox))
    return result.passed, result.detail


def test_a_python_check_wraps_the_answer_runs_the_tests_and_waits_for_the_marker():
    sandbox = Scripted()
    assert python_check(sandbox, timeout=7.5) == (True, "tests passed in 12 ms")
    assert sandbox.timeout == 7.5
    lines = sandbox.program.splitlines()
    assert lines[0] == "_answer = 'x = 1\\n'" and lines[1:6] == [
        "try:", "    exec(compile(_answer, 'answer.py', 'exec'), globals())", "except SystemExit:", "    pass", "del _answer",
    ]
    assert lines[6:9] == ["", "# --- evalbench tests ---", "assert x == 1"]
    marker = lines[-1]
    assert marker.startswith("print('evalbench-ok-") and len(marker) == len("print('evalbench-ok-')") + 16
    assert sandbox.program.endswith(")\n") and lines[-2] == ""
    assert python_check(Scripted()) == (True, "tests passed in 12 ms")
    other = Scripted()
    python_check(other)
    assert other.program.splitlines()[-1] != marker, "a new marker for every run, so an answer cannot print it"
    # The program really runs: the answer inside exec, then the tests, then the marker.
    scope: dict = {}
    exec(compile(sandbox.program.replace("print(", "seen = ("), "program", "exec"), scope)  # noqa: S102
    assert scope["x"] == 1 and scope["seen"].startswith("evalbench-ok-") and "_answer" not in scope


def test_a_python_check_says_how_the_run_ended():
    assert python_check(Scripted(timed_out=True, ok=False), timeout=2) == (False, "timed out after 2s")
    assert python_check(Scripted(timed_out=True, ok=False), timeout=0.5) == (False, "timed out after 0.5s")
    assert python_check(Scripted(killed=True, ok=False)) == (False, "killed: too much memory or output")
    assert python_check(Scripted(stdout="everything but the marker")) == (False, "exited before the tests finished")
    assert python_check(Scripted(stdout="", stderr="ignored")) == (False, "exited before the tests finished")
    trace = "Traceback (most recent call last):\n  File ...\nAssertionError: x should be 1\n\n  \n"
    assert python_check(Scripted(ok=False, exit_code=1, stderr=trace)) == (False, "AssertionError: x should be 1")
    assert python_check(Scripted(ok=False, exit_code=3, stderr="  \n")) == (False, "exit code 3")
    assert python_check(Scripted(ok=False, exit_code=1, stderr="E" * 130)) == (False, "E" * 119 + "…")
    assert python_check(Scripted(ok=False, exit_code=1, stderr="E" * 120)) == (False, "E" * 120)
    # A run that failed is a failure even if the marker is somewhere in its output.
    cheat = Scripted(ok=False, exit_code=1, stderr="boom")
    cheat.echo = True
    assert python_check(cheat) == (False, "boom")
    # A timeout or a kill counts before anything the run printed.
    both = Scripted(timed_out=True, killed=True)
    both.echo = True
    assert python_check(both, timeout=1) == (False, "timed out after 1s")
    killed = Scripted(killed=True)
    killed.echo = True
    assert python_check(killed) == (False, "killed: too much memory or output")


def test_each_kind_of_check_reads_the_part_of_the_answer_it_grades():
    fenced = 'Here:\n```python\nx = 1\n```\nand {"a": 1}'
    sandbox = Scripted()
    assert python_check(sandbox, fenced)[0] and sandbox.program.startswith("_answer = 'x = 1\\n'"), "python: the code block"
    python_check(sandbox, fenced, extract="full")
    assert sandbox.program.startswith("_answer = 'Here:"), "unless the check says otherwise"
    assert check(fenced, type="json", required=["a"])[0], "json: the first JSON value"
    assert check(fenced, type="exact", field="a", expect="1")[0], "a field: the JSON value too"
    assert check(fenced, type="length", unit="lines", min=5, max=5)[0], "everything else: the whole answer"
    assert check("<think>12345</think>ab", type="length", unit="chars", max=2)[0]


def test_a_check_result_carries_its_name_and_weight():
    result = asyncio.run(run_check(Check(type="contains", expect="a", weight=2.5, label="Says a"), "a", SANDBOX))
    assert result.to_dict() == {"type": "contains", "label": "Says a", "passed": True, "weight": 2.5, "detail": "all present"}
    result = asyncio.run(run_check(Check(type="length", max=1, field="reply"), '{"reply": "two words"}', SANDBOX))
    assert result.to_dict() == {"type": "length", "label": "Length (words) in reply", "passed": False, "weight": 1.0, "detail": "2 words (max 1)"}


def test_a_check_that_breaks_is_a_failed_check_not_a_failed_run():
    class Broken(Scripted):
        async def run(self, program, timeout=5.0):
            raise RuntimeError("the sandbox fell over")

    assert python_check(Broken()) == (False, "check failed to run: the sandbox fell over")

    class Missing(Scripted):
        async def run(self, program, timeout=5.0):
            from evalbench.sandbox import SandboxUnavailable

            raise SandboxUnavailable("no sandbox")

    from evalbench.sandbox import SandboxUnavailable

    with pytest.raises(SandboxUnavailable, match="no sandbox"):
        python_check(Missing())


def test_a_score_is_the_weighted_share_of_checks_passed():
    def graded(*passed_weights):
        task = Task(id="t", prompt="p", checks=[
            Check(type="contains", expect="yes" if ok else "zzz", weight=w) for ok, w in passed_weights
        ])
        return asyncio.run(grade(task, "yes", SANDBOX))

    checks, score, passed = graded((True, 1), (True, 2))
    assert (score, passed) == (1.0, True) and [c["passed"] for c in checks] == [True, True]
    assert checks[0] == {"type": "contains", "label": "Contains", "passed": True, "weight": 1.0, "detail": "all present"}
    assert graded((True, 1), (False, 2))[1:] == (0.3333, False), "rounded to four places"
    assert graded((False, 1), (True, 2))[1:] == (0.6667, False)
    assert graded((False, 0.5))[1:] == (0.0, False)
    assert graded((True, 0.5))[1:] == (1.0, True)


def test_wrapping_is_removed_from_an_answer_of_several_lines():
    from evalbench.checks import _strip_wrapping

    assert _strip_wrapping("**two\nlines**") == "two\nlines"
    assert _strip_wrapping('"two\nlines"') == "two\nlines"
    assert check('"Dear Sam,\nthank you."', type="exact", expect="Dear Sam, thank you")[0]


@pytest.mark.parametrize(
    "text, answer",
    [
        ("Answer: IX.", "IX"),
        ("Answer: **IX**", "IX"),
        ("Answer: **Monday.**", "Monday"),
        ('Answer: "Monday."', "Monday"),
        ("Answer: . Monday", ". Monday"),
    ],
)
def test_only_a_closing_full_stop_is_dropped_from_the_answer_line(text, answer):
    assert extract(text, "final_answer") == answer


def test_the_last_line_keeps_its_letters():
    assert extract("The numeral is\nXL.", "last_line") == "XL"
    assert extract("The numeral is\n**XXX**", "last_line") == "XXX"


def test_roman_numerals_are_compared_whole():
    assert check("XIX.", type="exact", expect="xix") == (True, 'matched "xix"')
    assert check("XI", type="exact", expect="XIX") == (False, 'expected "XIX", got "XI"')
    assert check("X", type="exact", expect="XX")[0] is False


@pytest.mark.parametrize("tag", ["python", "Python", "python3", "PYTHON3", "py"])
def test_a_block_marked_as_python_wins_over_a_longer_one_that_is_not(tag):
    text = (
        "Use it like this:\n```text\nprint(solve(1))  # a usage example, longer than the solution itself\n```\n"
        f"```{tag}\ndef solve(n): return n\n```"
    )
    assert extract(text, "code") == "def solve(n): return n\n"
    assert extract(text.replace(f"```{tag}", "```ruby"), "code").startswith("print(solve(1))")


def test_what_the_model_wrote_is_quoted_on_one_line():
    assert check("It  is\n\n 5", type="exact", expect="4") == (False, 'expected "4", got "It is 5"')


def test_numbers_are_equal_to_nine_places():
    assert check("1.0000000005", type="exact", expect="1")[0]
    assert not check("1.0000000015", type="exact", expect="1")[0]
    assert check("1000000.0005", type="exact", expect="1000000")[0], "the allowance grows with the number"
    assert not check("1000000.002", type="exact", expect="1000000")[0]
