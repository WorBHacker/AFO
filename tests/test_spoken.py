"""A line's length as it is read aloud (common/spoken.py)."""

from __future__ import annotations

import pytest

from common import spoken


@pytest.mark.parametrize(("line", "seconds"), [
    ("Ждём вас. Свежий кофе.", 2.32), ("Ждём вас с 8:00 до 21:30.", 3.68), ("Чашка — 190 рублей.", 2.36),
    ("Три знака вращаются в красном глазу.", 2.6), ("И взгляд уводит в тьму.", 2.44)])  # fmt: skip
def test_a_line_is_as_long_as_its_numbers_are_said(line, seconds):
    """64.9 (DirectorIssues, problem 276): the lines of the live films, read by CosyVoice3 - as long as this many
    seconds. By their characters alone the hours' line was to take 2.1 s and the price's 1.6: the film was joined, and
    its narrator cut. At the voices' pace they are found to a fifth now."""
    from hub import audio_cpp

    assert spoken.letters(line) / audio_cpp.SPEECH_CPS == pytest.approx(seconds, rel=0.22)


def test_a_number_is_counted_by_its_words():
    """A line of words alone is as long as it is; a number - about as its words are in Russian; a phone is said figure
    by figure; a sign stands for its word."""
    assert spoken.letters("Тёплый свет") == 11 and spoken.letters("") == 0
    for figures, words in (("190", "сто девяносто"), ("21", "двадцать один"), ("15", "пятнадцать"), ("7", "семь"),
                           ("0", "ноль"), ("100", "сто"), ("2026", "две тысячи двадцать шесть"),
                           ("25%", "двадцать пять процентов")):  # fmt: skip
        assert abs(spoken.letters(figures) - len(words)) <= 4, figures
    assert spoken.letters("89001234567") > 50 and spoken.letters("9:00") == spoken.letters("9")
