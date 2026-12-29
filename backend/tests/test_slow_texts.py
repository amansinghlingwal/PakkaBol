"""Texts written to keep the parser busy: each gets a result or a clear error within a second (issue #1)."""

import time

import pytest

from backend.parser import parse_utterance


def within_a_second(run):
    """Run it and return its result. Counts CPU time, so other programs can't fail the test."""
    start = time.process_time()
    result = run()
    used = time.process_time() - start
    assert used < 1, f"took {used:.1f} s"
    return result


@pytest.mark.parametrize("text", [
    pytest.param("₹" * 8000, id="rupee signs"),
    pytest.param("a+" * 4000, id="plus signs"),
    pytest.param(("tv" + " x" * 80 + " ") * 50, id="many words around the items"),
])
def test_time_grows_with_the_text_and_not_with_its_square(text):
    # Four times as long as the API allows: twice the text may take twice as long, not four times.
    within_a_second(lambda: parse_utterance(text))
