import re

from app.render import Code, Prose, highlight_code, language_label, page, render_plain, render_segments
from tests.test_ui import qapp  # noqa: F401 - the qapp fixture


def drawn(html: str) -> list[tuple[str, str, int]]:
    """The lines of a piece as Qt's rich text draws them: the number or mark, the words, how deep."""
    from PySide6.QtGui import QTextDocument

    doc, lines = QTextDocument(), []
    doc.setHtml(html)
    block = doc.begin()
    while block.isValid():
        kept = block.textList()
        mark = kept.itemText(block).strip() if kept else ""
        mark = "•" if kept and not mark.rstrip(".").isalnum() else mark
        lines.append((mark, block.text().strip(), kept.format().indent() if kept else block.blockFormat().indent()))
        block = block.next()
    return lines


def test_a_numbered_list_with_code_in_its_items_keeps_its_numbers(qapp):  # noqa: F811
    """Ч53 (the «Чаты» audit of 2026-12-14): steps with commands in them - «1. … ```bash … ``` 2. …» - lost their
    numbers after the first block of code: the prose is cut there, and the piece after had no list."""
    text = (
        "Как поставить:\n\n1. Первый шаг\n\n   ```bash\n   pip install x\n   ```\n\n   и проверьте\n2. Второй\n"
        "   - одно\n\n     ```python\n     print(1)\n     ```\n   - другое\n"
        "3. ```\n   z\n   ```\n4. Четвёртый\n5. Пятый\n\nКонец\n"
    )
    for paragraphs in (False, True):  # an answer that is there, and one being written
        found = render_segments(text, paragraphs=paragraphs)
        pieces = [s.code if isinstance(s, Code) else drawn(s.html) for s in found]
        if paragraphs:  # the words before the list are a piece of their own then
            pieces[0:2] = [pieces[0] + pieces[1]]
        assert pieces == [
            [("", "Как поставить:", 0), ("1.", "Первый шаг", 1)],
            "pip install x",
            [("", "и проверьте", 1), ("2.", "Второй", 1), ("•", "одно", 2)],  # on the old code no «2.»
            "print(1)",
            [("•", "другое", 2), ("3.", "", 1)],
            "z",
            [("4.", "Четвёртый", 1), ("5.", "Пятый", 1), ("", "Конец", 0)],
        ]
    (one, _, two) = render_segments("1. a\n   ```\n   x\n   ```\n   b\n2. c\n")  # a tight list: no paragraphs in it
    assert (drawn(one.html), drawn(two.html)) == ([("1.", "a", 1)], [("", "b", 1), ("2.", "c", 1)])
    (whole,) = render_segments("3. a\n4. b\n")  # with no code in it - as it was
    assert whole.html == '<ol start="3">\n<li>a</li>\n<li>b</li>\n</ol>\n'


def test_code_blocks_become_their_own_segments():
    segments = render_segments("Пример:\n\n```python\nprint('привет')\n```\n\nи всё")
    assert [type(s) for s in segments] == [Prose, Code, Prose]
    assert segments[1] == Code("python", "print('привет')")
    assert "Пример:" in segments[0].html and "и всё" in segments[2].html


def test_code_blocks_keep_their_order_and_indented_code_counts():
    segments = render_segments("```\na\n```\n\ntext\n\n```js\nb\n```\n\n    indented\n")
    codes = [s for s in segments if isinstance(s, Code)]
    assert codes == [Code("", "a"), Code("js", "b"), Code("", "indented")]


def test_raw_html_from_the_model_is_escaped():
    (prose,) = render_segments("<script>alert(1)</script> <b>bold</b>")
    assert "<script>" not in prose.html
    assert "&lt;script&gt;" in prose.html


def test_a_picture_in_the_models_text_is_a_link_not_a_picture():
    """The «Чаты» audit of 2026-12-14, Ч30: `![](address)` came out as an <img>, and Qt's rich text fetches what an
    <img> names by itself, the moment the answer is laid out - from the web, from another computer's shared folder,
    from this disk: a request the person did not make, to an address the model (or a page it read) chose. A picture
    is its words as a link to a web address - opened only by a click - and plain words for any other address."""
    (prose,) = render_segments("Смотрите: ![схема](https://example.com/a.png?q=1&z=2) и ![](http://example.com/b.png)")
    assert "<img" not in prose.html
    assert '<a href="https://example.com/a.png?q=1&amp;z=2">картинка: схема</a>' in prose.html
    assert '<a href="http://example.com/b.png">картинка: http://example.com/b.png</a>' in prose.html
    for address in ("//host/share/x.png", "\\\\\\\\host\\\\share\\\\x.png", "C:/Users/me/x.png", "x.png",
                    "file:///C:/x.png", "ftp://host/x.png"):  # fmt: skip
        (prose,) = render_segments(f"![снимок]({address})")
        assert "<img" not in prose.html and "<a " not in prose.html, (address, prose.html)
        assert "снимок" in prose.html
    (prose,) = render_segments("![по ссылке][1]\n\n[1]: https://example.com/c.png")  # a picture by its reference
    assert "<img" not in prose.html and '<a href="https://example.com/c.png">картинка: по ссылке</a>' in prose.html
    (prose,) = render_segments('![<b>жирно</b> & "кавычки"](https://example.com/d.png)')
    assert 'картинка: &lt;b&gt;жирно&lt;/b&gt; &amp; "кавычки"' in prose.html  # its words stay words


def test_a_nul_in_the_text_cannot_fake_a_code_block():
    segments = render_segments("a\x000\x00b")
    assert all(isinstance(s, Prose) for s in segments)


def test_tables_and_inline_code():
    (prose,) = render_segments("| a | b |\n|---|---|\n| `x` | 2 |\n")
    # Д4.4: no grid all round - the table on the card's soft ground, its head in muted bold
    assert '<table border="0"' in prose.html and 'width="100%" bgcolor="#' in prose.html
    assert prose.html.count('<th align="left" style=') == 2 and "font-weight: 600" in prose.html
    assert "<code>x</code>" in prose.html


def test_highlighting_and_language_names():
    tags = highlight_code("def f(): pass", "python")
    # tags Qt reads fast (no CSS spans to parse); plain text keeps the window's own colour
    assert '<font color="#' in tags and "<span" not in tags and "def" in tags
    assert highlight_code("plain <text>", "no-such-language") == "plain &lt;text&gt;"
    assert language_label("py") == "python"
    assert language_label("") == "текст"
    assert language_label("no-such-language") == "no-such-language"


def test_plain_text_keeps_line_breaks_and_escapes():
    html = render_plain("строка 1\n<строка 2>")
    assert "white-space:pre-wrap" in html and "line-height:140%" in html
    assert "&lt;строка 2&gt;" in html


def test_page_carries_the_style_sheet():
    document = page("<p>x</p>")
    assert "<style>" in document and "line-height: 140%" in document


def test_colours_follow_the_current_palette():
    from app import palette

    try:
        palette.use(palette.LIGHT)
        light_css, light_code = page("x"), highlight_code("def f(): pass", "python")
        palette.use(palette.DARK)
        dark_css, dark_code = page("x"), highlight_code("def f(): pass", "python")
    finally:
        palette.use(palette.DARK)
    assert palette.LIGHT.text_soft in light_css and palette.DARK.text_soft in dark_css
    assert light_code != dark_code  # a light Pygments style in the light theme


def test_both_palettes_define_every_token_and_dark_has_no_pure_black():
    from dataclasses import fields

    from app import palette

    for field in fields(palette.Palette):
        assert getattr(palette.LIGHT, field.name) is not None
        assert getattr(palette.DARK, field.name) is not None
    dark_colours = [v for v in vars(palette.DARK).values() if isinstance(v, str) and v.startswith("#")]
    assert "#000000" not in dark_colours


def test_a_streamed_answers_prose_is_cut_between_its_blocks_only():
    """Д9.3: as it streams, an answer's prose is a piece a paragraph, list or quote - never cut inside one, nor
    before a heading or a table (more or less room above them than between two pieces), nor after a list with code in
    it (its end goes on with the prose after it). Its pieces are its one piece's HTML, cut."""
    text = ("Первый абзац.\n\n## Заголовок\n\nВторой.\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n- один\n\n- два\n\n"
            "> цитата\n>\n> дальше\n\n- в списке код:\n\n  ```py\n  x = 1\n  ```\n\nПосле списка.\n\n```js\nb\n```\n\n"
            "После кода.\n\nКонец.")  # fmt: skip
    whole, cut = render_segments(text), render_segments(text, paragraphs=True)
    assert [type(s) for s in whole] == [Prose, Code, Prose, Code, Prose]
    assert [type(s) for s in cut] == [Prose] * 5 + [Code, Prose, Code, Prose, Prose]
    starts = ["<p>Первый", "<p>Второй", "<ul>\n<li>\n<p>один", "<blockquote>", "<ul>\n<li>\n<p>в списке",
              "<p>После списка", "<p>После кода", "<p>Конец"]  # fmt: skip
    prose = [s for s in cut if isinstance(s, Prose)]
    assert [s.html[: len(start)] for s, start in zip(prose, starts, strict=True)] == starts
    assert "<h2>" in cut[0].html and "<table" in cut[1].html  # with the piece before them
    joined, run = [], ""
    for s in cut:
        if isinstance(s, Code):
            joined, run = [*joined, run, s], ""
        else:
            run += s.html
    assert [*joined, run] == [p if isinstance(p, Code) else p.html for p in whole]


def test_an_address_in_plain_words_is_a_link():
    """Ч74 (the «Чаты» audit of 2026-12-14): models write most addresses so, and they could not be pressed."""

    def links(text):
        return re.findall(r'<a href="([^"]*)">', "".join(s.html for s in render_segments(text) if isinstance(s, Prose)))

    assert links("Смотри https://a.b/c_d_e, и (http://x.y/z).") == ["https://a.b/c_d_e", "http://x.y/z"]
    assert links("https://ru.wikipedia.org/wiki/Чай_(напиток)") == ["https://ru.wikipedia.org/wiki/Чай_(напиток)"]
    assert links("**https://a.b/?x=1&y=2**") == ["https://a.b/?x=1&amp;y=2"]
    assert links("`https://a.b` и [слово](https://c.d) и <https://e.f>") == ["https://c.d", "https://e.f"]
    assert links("https:// и file://a/b и javascript:alert(1)") == []
    assert "<script" not in render_segments("https://a.b/<script>alert(1)</script>")[0].html


def test_a_number_keeps_its_unit_where_a_line_wraps():
    """Д16.2: a menu's note wrapped as «звук 48 / кГц», «· не / скачана, 1,9 ГБ», the Studio's «2,6 / ГБ»."""
    from app.ui.theme import unbroken

    assert unbroken("звук 48 кГц · не скачана, 1,9 ГБ, 30.0 т/с, 5 мин") == (
        "звук 48\xa0кГц · не\xa0скачана, 1,9\xa0ГБ, 30.0\xa0т/с, 5\xa0мин"
    )
    assert unbroken("10 сценариев, 3 часа, кино, 2 сцены") == "10 сценариев, 3 часа, кино, 2 сцены"  # words stay


def test_a_formula_reads_as_on_paper(qapp):  # noqa: F811
    """Д16.1 (the user's look at the test copy, 2026-12-17): «\\( 12537 \\div 3 = 4179 \\)» stood as
    «( 12537 ÷ 3 = 4179 )» - Markdown ate the backslashes, and «3^4» stayed as typed."""
    from app.formulas import to_html

    def shown(text):
        prose = "".join(s.html for s in render_segments(text) if isinstance(s, Prose))
        return [line for _mark, line, _depth in drawn(prose)], prose

    lines, prose = shown(
        "Делим: \\( 12537 \\div 3 = 4179 \\), итог \\( 564165 = 5 \\times 3^4 \\times 7 \\times 199 \\)"
    )
    assert lines == ["Делим: 12537 ÷ 3 = 4179, итог 564165 = 5 × 34 × 7 × 199"]
    assert "3<sup>4</sup>" in prose and "\\" not in prose and "( 12537" not in prose
    assert shown("$x^{2} + y_1 = \\frac{a+b}{2}$")[1].count("<i>") == 4  # x, y, a, b in italics
    assert to_html("x^{2} + y_1 = \\frac{a+b}{2}") == (
        "<i>x</i><sup>2</sup> + <i>y</i><sub>1</sub> = (<i>a</i>+<i>b</i>)/2"
    )
    assert to_html("\\sqrt[3]{27} = 3, \\sqrt{a^2+b^2}") == (
        "<sup>3</sup>√27 = 3, √(<i>a</i><sup>2</sup>+<i>b</i><sup>2</sup>)"
    )
    assert to_html("\\alpha \\leq \\pi \\cdot r \\to \\infty") == "α ≤ π · <i>r</i> → ∞"
    assert to_html("\\text{if} x \\in \\mathbb{R}, \\sin x \\ne 0") == "if <i>x</i> ∈ ℝ, sin <i>x</i> ≠ 0"
    assert to_html("\\left( \\frac{1}{2} \\right)^{-1} = 2") == "( 1/2 )<sup>−1</sup> = 2"
    assert to_html("\\hat{x} + \\overline{AB} + \\unknown") == "<i>x\u0302</i> + A\u0305B\u0305 + unknown"
    assert to_html("<script> a \\& b") == "&lt;<i>script</i>&gt; <i>a</i> &amp; <i>b</i>"  # never taken as HTML

    # prices stay prices; a code span and an escaped «\$» are never a formula; an unclosed one stays as written
    for text in ("С $5 до $10 в день", "`$x$` и `\\(y\\)`", "\\$5 и \\$6", "Начало \\( x + 1"):
        assert "<i>" not in shown(text)[1], text
    assert shown("С $5 до $10 в день")[0] == ["С $5 до $10 в день"]
    assert shown("Начало \\( x + 1")[0] == ["Начало ( x + 1"]

    # a formula on its own lines stands in the middle; one among words stays in the line
    for text in ("$$\nE = mc^2\n$$", "\\[\nE = mc^2\n\\]"):
        assert shown(text)[1].startswith('<p align="center">') and shown(text)[0] == ["E = mc2"]
    assert 'align="center"' not in shown("Известно: $$E = mc^2$$, где c — скорость света")[1]
