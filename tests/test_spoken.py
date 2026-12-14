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


@pytest.mark.parametrize(("line", "said"), [
    ("Ждём вас с 8:00 до 21:30.", "Ждём вас с восьми до двадцати одного тридцати."),
    ("Начало в 9:05, а в 10:00 — чай.", "Начало в девять ноль пять, а в десять ноль-ноль — чай."),
    ("К 3:00, к 21", "К трём, к двадцати одному"),
    ("Чашка — 190 рублей, 2 чашки — 350 ₽", "Чашка — сто девяносто рублей, две чашки — триста пятьдесят рублей"),
    ("От 1 900 ₽ до 21 ₽", "От тысячи девятисот рублей до двадцати одного рубля"),
    ("Скидка 15%, до 50%, 1%", "Скидка пятнадцать процентов, до пятидесяти процентов, один процент"),
    ("8 800 555-35-35", "восемь, восемьсот, пятьсот пятьдесят пять, тридцать пять, тридцать пять"),
    ("+7 (916) 123-45-07", "семь, девятьсот шестнадцать, сто двадцать три, сорок пять, ноль семь"),
    ("Открытие 5 сентября и 31 мая", "Открытие пятого сентября и тридцать первого мая"),
    ("22 недели, 1 минута, 2 часа", "двадцать две недели, одна минута, два часа"),
    ("100500 шагов, 2 000 000 звёзд", "сто тысяч пятьсот шагов, два миллиона звёзд"),
    ("В 2026 году, 4,5 звезды, 3D, 2:1", "В 2026 году, 4,5 звезды, 3D, 2:1")])  # fmt: skip
def test_the_figures_of_a_line_are_written_as_they_are_said(line, said):
    """64.10 (DirectorIssues, problem 280): a voice in a tone read «190 рублей» as «тутьме сто рублей», «21:30» as
    «двадцати пятий»; written in words they are read right. What is not known how to say stays in figures."""
    assert spoken.said(line) == said


@pytest.mark.parametrize(("line", "heard", "clear"), [
    ("Гляди ближе.", "Гляди ближе.", True), ("Гляди ближе.", "К лети ближе.", False),
    ("Гляди ближе.", "Клити плише.", False), ("Тише, он спит.", "Тише он спит", True),
    ("Тише, он спит.", "", False), ("Чашка — 190 рублей.", "Чашка — 190 ₽.", True),
    ("Чашка — 190 рублей.", "Чашка 1 900 ₽.", False), ("Чашка — сто девяносто рублей.", "Чашка 190 ₽.", True),
    ("Ждём вас с 8:00 до 21:30.", "Ждём вас с 8:0 до 21:30.", True),
    ("Ждём вас с 8:00 до 21:30.", "Ждём вас с 8 до 20, 1:30.", True),
    ("Ждём вас с 8:00 до 21:30.", "Ждём вас с 8:0 до 20биентрец.", False),
    ("Ждём вас с 8:00 до 21:30.", "Ждём вас с 8:00 до 21:50.", False),
    ("Позвоните нам: 8 800 555-35-35.", "Позвоните нам, 8800555-35.", True),
    ("Наш дождевик не промокает.", "Наш дождевик не промыкает.", True)])  # fmt: skip
def test_a_reading_is_told_from_its_line_by_what_was_heard(line, heard, clear):
    """64.10: what the recogniser (GigaAM v3) wrote of real readings on the stand, 2026-12-13. It writes figures for
    what was said in words, and now and then a letter of its own: neither is a spoilt word; another number is."""
    from hub import audio_cpp

    assert (spoken.alike(line, heard) >= audio_cpp.CLEAR) is clear
