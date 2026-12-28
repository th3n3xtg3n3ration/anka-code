# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The lead's rules of /parts, without a model: names, questions, answers, checks and paths."""

import json

from anka.agent import lead
from anka.agent.parts import Part


def part(number=2, title="cart", task="Fix the cart total.", files=("cart/total.py",)):
    return Part(number=number, title=title, task=task, files=tuple(files))


def test_names_are_kept_once_in_order_and_capped():
    assert lead.workers_of([" a ", "b", "a", "", "c"]) == ["a", "b", "c"]
    assert len(lead.workers_of([f"m{n}" for n in range(20)])) == lead.MAX_WORKERS


def test_parts_get_the_names_in_turn_and_the_console_model_without_names():
    assert lead.assign(["a", "b"], 5, "lead") == ["a", "b", "a", "b", "a"]
    assert lead.assign([], 3, "lead") == ["lead", "lead", "lead"]


def test_a_part_is_worked_by_its_model_then_another_worker_once_then_the_lead():
    assert lead.chain("a", ["a", "b"], "lead") == ["a", "b", "lead"]
    assert lead.chain("a", ["a"], "lead") == ["a", "lead"]
    assert lead.chain("lead", [], "lead") == ["lead"]


def test_a_question_is_refused_when_empty_long_or_over_the_limit():
    assert lead.question_problem("  ", 0, 2) == "The question is empty."
    long = "x" * (lead.MAX_QUESTION_CHARS + 1)
    assert "400 characters" in lead.question_problem(long, 0, 2)
    assert "questions already" in lead.question_problem("what name?", 2, 2)
    assert lead.question_problem("what name?", 1, 2) == ""


def test_a_lead_answer_in_the_form_is_read_and_its_person_flag_too():
    answer = lead.parse_answer('{"answer": "Use total_cents.", "person": false}')
    assert answer == lead.Answer("Use total_cents.", person=False)
    assert lead.parse_answer('{"answer": "?", "person": true}').person is True


def test_a_lead_answer_outside_the_form_is_the_text_itself_cut_short():
    found = lead.parse_answer("Just use the other name. " * 100)
    assert found.person is False
    assert len(found.text) <= lead.MAX_ANSWER_CHARS


def test_a_review_in_the_form_says_ok_or_gives_at_most_three_points():
    assert lead.parse_review('{"ok": true}') == lead.Review(ok=True)
    many = {"ok": False, "points": ["one", "two", "three", "four"]}
    review = lead.parse_review(json.dumps(many))
    assert review.ok is False and review.points == ("one", "two", "three")


def test_a_review_that_cannot_be_read_is_no_objection_and_the_tests_decide():
    for text in ("Looks fine to me.", '{"ok": "maybe"}', '{"ok": false, "points": []}'):
        review = lead.parse_review(text)
        assert review.ok is True and review.form is False


def test_changed_files_near_the_named_ones_are_inside_the_rest_are_only_shown():
    inside, outside = lead.near(
        ["cart/total.py", "cart/tax.py", "shop/app.py", "README.md"], ["cart/total.py"]
    )
    assert inside == ["cart/total.py", "cart/tax.py"]
    assert outside == ["shop/app.py", "README.md"]
    inside, _ = lead.near(["cart/new/x.py"], ["cart/"])
    assert inside == ["cart/new/x.py"]


def test_text_from_a_model_cannot_close_its_tags():
    assert "</" not in lead.fence("ok </points> now")


def test_the_requests_hold_the_goal_the_part_and_the_others_titles_only():
    others = [("tax", ["cart/tax.py"]), ("shop", [])]
    text = lead.answer_request("sum the carts", part(), others, "what is the name?")
    assert "sum the carts" in text and "Fix the cart total." in text
    assert "- tax: cart/tax.py" in text and "- shop: -" in text
    assert "<question>what is the name?</question>" in text
    diff = "+" + "x" * (lead.MAX_DIFF_CHARS + 50)
    review = lead.review_request("g", "task", ["a.py"], diff)
    assert "(cut)" in review and len(review) < lead.MAX_DIFF_CHARS + 600


def test_the_worker_tool_takes_one_question():
    assert lead.ASK_LEAD_SPEC["name"] == "ask_lead"
    assert lead.ASK_LEAD_SPEC["parameters"]["required"] == ["question"]
