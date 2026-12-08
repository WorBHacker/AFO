"""«Уютные сценки» (Design.md, Д5.1): the line drawings of what AFO does, frame by frame, in two colours."""

import re

import pytest
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

from tests.test_ui import qapp  # noqa: F401 - the qapp fixture

# Design.md, «Сценки действий»: what AFO does -> its scene
TABLE = {
    "Модель думает и пишет ответ": "tea",
    "Модель загружается в память": "kettle",
    "Скачивается модель или часть": "jar",
    "Рисуется картинка": "brush",
    "Снимается видео": "projector",
    "Музыка и звуки": "record",
    "Голос": "radio",
    "Агент работает": "lamp",
    "Поиск в сети и по файлам": "flashlight",
    "Команды, тесты, сборка": "fireplace",
    "Ждёт человека": "cat-watch",
    "Тихие часы, простой": "cat-sleep",
    "Готово": "cookie",
    "Не вышло": "candle-out",
}
CALM, LIVE = "#8c8499", "#b8a4e3"


def drawn(text: str, side: int = 96) -> QImage:
    image = QImage(side, side, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    renderer = QSvgRenderer(QByteArray(text.encode()))
    assert renderer.isValid(), text
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, side, side))
    painter.end()
    return image


def pixels(image: QImage, colour: str | None = None, alpha: int = 200) -> int:
    """How many points are drawn - of `colour` (close to it, at least `alpha` seen), or of any."""
    want = QColor(colour) if colour else None
    count = 0
    for y in range(image.height()):
        for x in range(image.width()):
            seen = image.pixelColor(x, y)
            if want is None:
                count += seen.alpha() > 0
            elif seen.alpha() > alpha and all(
                abs(a - b) < 24 for a, b in zip(seen.getRgb()[:3], want.getRgb()[:3], strict=True)
            ):
                count += 1
    return count


def test_every_scene_of_the_table_is_drawn_of_three_to_five_parts_and_its_live_part_moves(qapp):  # noqa: F811
    """Each scene of Design.md's table is a drawing of three to five named parts, the live one in the second colour;
    one that goes has frames that differ, and the frame it rests on is one of them."""
    from app.ui import scenes

    assert set(TABLE.values()) == scenes.NAMES
    for name in scenes.NAMES:
        count = scenes.frames(name)
        assert 0 <= scenes.still(name) < count, name
        looks = set()
        for frame in range(count):
            text = scenes.svg(name, frame, 60, CALM, LIVE, 48)
            parts = re.findall(r'data-part="([^"]+)"', text)
            assert 3 <= len(parts) <= 5 and len(set(parts)) == len(parts), (name, parts)
            assert f'stroke="{LIVE}"' in text and f'stroke="{CALM}"' in text, name
            assert "{" not in text, name  # every colour and width filled in
            image = drawn(text)
            assert pixels(image) > 300, (name, frame)
            looks.add(bytes(image.constBits()))
        # it moves: a sweep there and back shows a look twice, but half of the frames at least are new
        assert len(looks) * 2 >= count and (len(looks) > 1 or name == "cookie"), (name, len(looks), count)


def test_the_jar_fills_as_far_as_the_download_has_come(qapp):  # noqa: F811
    from app.ui import scenes

    jars = [drawn(scenes.svg("jar", 0, level, CALM, LIVE, 48), 192) for level in (0, 30, 70, 100)]
    filled = [pixels(image, LIVE, alpha=60) for image in jars]  # its ground is the live colour, faint
    assert filled[0] < filled[1] < filled[2] < filled[3], filled


def test_a_large_scene_draws_a_thinner_line_to_its_drawing(qapp):  # noqa: F811
    """Up to 24 points a scene's line is an icon's (1.75 of 24); at 96 points it is 2.25 points, not 7."""
    from app.ui import scenes

    assert scenes.width(16) == scenes.width(24) == scenes.ICON_WIDTH
    assert scenes.width(96) * 96 / 24 == pytest.approx(2.25)
    assert 'stroke-width="0.562"' in scenes.svg("tea", 0, 0, CALM, LIVE, 96)


def test_a_small_cat_leaves_out_its_small_lines_and_a_large_one_has_them_all(qapp):  # noqa: F811
    """The cats are the user's drawing (2026-12-08): whiskers, a mouth, the legs' inner lines, a tail of two lines. At
    the capsule's 22 points those closed up into a blot: below SMALL points they are left out and the tail is one line;
    large, the whole drawing - and either way three to five parts, every colour filled in."""
    from app.ui import scenes

    for name in ("cat-watch", "cat-sleep"):
        small, large = scenes.svg(name, 0, 0, CALM, LIVE, 22), scenes.svg(name, 0, 0, CALM, LIVE, 96)
        assert "data-large" not in small and "data-small" not in large, name
        assert "data-large" in large and "{" not in small + large, name
        assert len(re.findall("<path", large)) > len(re.findall("<path", small)), name
        assert pixels(drawn(small, 44)) > 60, name  # still a cat, as the window asks for it: twice its points
    assert "data-small" in scenes.svg("cat-watch", 0, 0, CALM, LIVE, 22)  # the tail: one line


def test_the_provider_draws_a_frame_in_its_two_colours_and_any_word_it_does_not_know_as_tea(qapp):  # noqa: F811
    from app.ui.scenes import SceneProvider, parse

    assert parse("jar/4/60?112233-445566") == ("jar", 4, 60, "#112233", "#445566")
    assert parse("nothing/x?") == ("tea", 0, 0, "#888888", "#888888")
    provider = SceneProvider()
    image = provider.requestImage("tea/2?8c8499-b8a4e3", QSize(), QSize(96, 96))
    assert (image.width(), image.height()) == (96, 96)
    assert pixels(image, CALM) > 50 and pixels(image, LIVE, alpha=120) > 5  # the cup and the steam (fading)
    other = provider.requestImage("cat-watch/0?8c8499-b8a4e3", QSize(), QSize(96, 96))
    assert other.constBits() != image.constBits()
