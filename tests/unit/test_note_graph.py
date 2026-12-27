# Copyright 2026 The Anka Code Authors
# SPDX-License-Identifier: MIT
"""The memory graph of the window: a line where notes name each other or share words."""

from anka.desktop import note_graph


def test_notes_that_share_two_words_are_linked_and_others_are_not():
    graph = note_graph.build(["Use tabs in Python files", "Python files use tabs", "Likes cats"])
    assert [(link["a"], link["b"], link["why"]) for link in graph["links"]] == [(0, 1, "shared")]


def test_a_note_that_names_another_is_linked_as_named():
    graph = note_graph.build(["Use tabs", "Use tabs in Python files"])
    assert graph["links"] == [{"a": 0, "b": 1, "why": "named"}]


def test_one_shared_word_is_not_enough():
    assert note_graph.build(["Python is used here", "Python again"])["links"] == []


def test_empty_notes_are_dropped_and_the_count_is_kept():
    graph = note_graph.build(["", "   ", "one note"])
    assert graph["total"] == 1 and len(graph["nodes"]) == 1


def test_a_big_memory_draws_only_the_first_sixty_and_says_how_many_are_left():
    graph = note_graph.build([f"note number {n}" for n in range(70)])
    assert len(graph["nodes"]) == note_graph.MAX_NODES
    assert graph["hidden"] == 10 and graph["total"] == 70


def test_labels_are_cut_and_spaces_made_plain():
    graph = note_graph.build(["a\n\nb " + "x" * 300])
    assert len(graph["nodes"][0]["label"]) == note_graph.LABEL
    assert "\n" not in graph["nodes"][0]["label"]


def test_positions_are_on_a_circle_inside_the_box():
    graph = note_graph.build([f"n{n}" for n in range(8)])
    for item in graph["nodes"]:
        assert 0 <= item["x"] <= 100 and 0 <= item["y"] <= 100
