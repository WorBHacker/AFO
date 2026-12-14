"""64.11: the language of a film's narrator - which one a text is in (common/tongues.py), its numbers in words
(common/figures.py), a reading told from its line (common/spoken.py), what the director is asked for, the subtitles."""

import array
import itertools
import json
import shutil
import wave
from pathlib import Path

import pytest

from common import counting, figures, spoken, tongues
from hub import audio_cpp, director, ffmpeg


@pytest.mark.parametrize(("text", "language"), [
    ("Свет, который ждёт вас дома.", "ru"), ("Свіжа кава щоранку, чекаємо", "uk"), ("تألق كل صباح", "ar"),
    ("靠近一点看。", "zh"), ("もっと近くで見て。", "ja"), ("더 가까이 보세요.", "ko"), ("Κοιτάξτε πιο κοντά", "el"),
    ("We're open from 8:00 to 21:30.", "en"), ("Wir haben bis 21:30 Uhr geöffnet.", "de"),
    ("Du thé chaud par tous les temps.", "fr"), ("Una taza de café por 190 pesos, ¿y tú?", "es"),
    ("Uma xícara de café por 19 reais, só para você.", "pt"), ("Una tazza di caffè a 190 euro per voi.", "it"),
    ("Her sabah taze kahve, sadece sizin için", "tr"), ("Świeża kawa każdego ranka, tylko u nas", "pl"),
    ("Kopi segar setiap pagi untuk anda", "id"), ("Färskt kaffe varje morgon för dig", "sv"),
    ("Verse koffie, elke ochtend voor u klaar", "nl"), ("Cà phê tươi mỗi sáng cho bạn", "vi"),
    ("Реклама Nike Air", "ru"), ("Nike Air Max", ""), ("", "")])  # fmt: skip
def test_the_language_of_a_text_is_known_by_its_letters_and_its_little_words(text, language):
    """Letters tell most; Latin ones do not: such a text is told by its little words. One that has none is not known."""
    assert tongues.one(text) == language


def test_a_films_language_is_the_one_chosen_then_its_lines_then_its_ideas():
    lines = ["Look closer.", "", "It is the light that waits for you at home."]
    assert tongues.of_film("Ролик о лампе", lines) == "en" and tongues.of_film("Ролик о лампе", []) == "ru"
    assert tongues.of_film("Ролик о лампе", lines, "de") == "de" and tongues.of_film("", []) == ""
    assert tongues.may_be("Guten Morgen", "de") and not tongues.may_be("Доброе утро", "de")
    assert tongues.may_be("おはよう", "ja") and not tongues.may_be("Good morning", "ja") and tongues.may_be("x", "")
    read = {code for m in audio_cpp.models_of("voice") for code in audio_cpp.MODELS[m]["languages"]}
    assert read == set(tongues.NAMES)  # what the voices read is what can be chosen
    assert audio_cpp.hears("ru") == "words" and audio_cpp.hears("de") == "words_all" == audio_cpp.hears("")
    # (64.12) Norwegian, Swahili and Lao are heard too, though the recogniser's authors do not name them
    unheard = [code for code in tongues.NAMES if not audio_cpp.hears(code)]
    assert sorted(unheard) == ["he", "km", "my"]


def test_a_text_surely_in_another_language_is_told_from_one_that_may_be_in_its_own():
    """64.12: what a storyboard is held against. Letters tell at once; Latin words only when they are of the language
    the idea is in - a guess between two others is no ground to ask again."""
    other = tongues.is_other
    assert other("Капучино за 190 рублей.", "da", "ru") and other("Mist drifts over the hill", "ru", "ru")
    assert other("Look closer, it is the light that waits for you", "de", "en")
    assert not other("Schau genauer hin, das Licht wartet auf dich", "de", "en")
    assert not other("Guarda da vicino la luce di casa", "es", "en")  # whose words these are is a guess
    assert not other("", "da", "ru") and not other("8:00-21:30", "ru", "ru") and not other("Nike Air", "", "")
    assert not other("Vi har det hele for dig", "no", "da")  # so near that nobody tells them apart


@pytest.mark.parametrize(("language", "line", "said"), [
    ("en", "We're open from 8:00 to 21:30.", "We're open from eight o'clock to twenty-one thirty."),
    ("en", "Open 9 am to 9:05pm", "Open nine AM to nine oh five PM"),
    ("en", "15% off until September 5.", "fifteen percent off until September fifth."),
    ("en", "Since 1995: $4.50, £1, 1,250 cups", "Since nineteen ninety-five: four dollars and fifty cents, one pound, "
                                                "one thousand two hundred fifty cups"),
    ("en", "Call 1 800 555 35 35", "Call one, eight hundred, five five five, three five, three five"),
    ("en", "Only 3D, A4, F-16, 555-3535, 3:2", "Only 3D, A4, F-16, 555-3535, 3:2"),
    ("en", "Open 8:00-21:30, 9 am – 5 pm, 8-10 people", "Open eight o'clock to twenty-one thirty, nine AM to five PM, "
                                                        "eight to ten people"),
    ("ru", "Ждём вас 8:00–21:30", "Ждём вас с восьми до двадцати одного тридцати"),
    ("de", "8:00-21:30 Uhr, 12–15 €", "acht Uhr bis einundzwanzig Uhr dreißig, zwölf bis fünfzehn Euro"),
    ("fr", "Ouvert 8h-21h30, de 8h-9h", "Ouvert de huit heures à vingt et une heures trente, de huit heures à neuf "
                                        "heures"),
    ("es", "Abierto 8:00-21:30", "Abierto de ocho a veintiuna treinta"),
    ("zh", "营业时间8:00-21:30", "营业时间八点到二十一点三十分"), ("ja", "8:00〜21:30", "八時から二十一時三十分"),
    ("ko", "8:00~21:30", "여덟 시부터 이십일 시 삼십 분"),
    ("de", "Von 8:00 bis 21:30 Uhr", "Von acht Uhr bis einundzwanzig Uhr dreißig"),
    ("de", "15 % Rabatt bis zum 5. September.", "fünfzehn Prozent Rabatt bis zum fünften September."),
    ("de", "Seit 1995: 4,50 €, 1.900 Tassen, 1 Tag", "Seit neunzehnhundertfünfundneunzig: vier Euro fünfzig, "
                                                     "eintausendneunhundert Tassen, 1 Tag"),
    ("fr", "Ouvert de 8h00 à 21h30.", "Ouvert de huit heures à vingt et une heures trente."),
    ("fr", "Dès le 1er mai, 80 places, 191 euros, 21 tasses",
     "Dès le premier mai, quatre-vingts places, cent quatre-vingt-onze euros, 21 tasses"),
    ("es", "Abrimos de 8:00 a 21:30.", "Abrimos de ocho a veintiuna treinta."),
    ("es", "500 tazas, 500 pesos, 15 %", "quinientas tazas, quinientos pesos, quince por ciento"),
    ("pt", "R$ 19,90 das 8:00 às 21:30", "dezenove reais e noventa das oito às vinte e uma e trinta"),
    ("it", "Dalle 8:00 alle 21:30, 190 euro", "Dalle otto alle ventuno e trenta, centonovanta euro"),
    ("zh", "营业时间8:00到21:30。", "营业时间八点到二十一点三十分。"),
    ("zh", "2026年9月5日，105元", "二零二六年九月五日，一百零五元"),
    ("ja", "9月5日まで15%割引。", "九月五日まで十五パーセント割引。"), ("ja", "一杯190円", "一杯百九十円"),
    ("ko", "8:00부터 21:30까지", "여덟 시부터 이십일 시 삼십 분까지"),
    ("ko", "6월 10일, 1900원", "유월 십일, 천구백원"),
    ("fr", "190 ₽", "cent quatre-vingt-dix roubles"), ("ko", "1,900,000원", "백구십만원"),
    ("uk", "15% знижки", "15% знижки"), ("", "15% off", "15% off")])  # fmt: skip
def test_the_figures_of_a_line_are_written_as_its_language_says_them(language, line, said):
    """DirectorIssues, problem 283: the voices read «15 % Rabatt» as «Fifteen Prozent», «8h00» as «haut». What is not
    known how to say - and all the figures of a language not known here - stays in figures."""
    assert spoken.in_words(line, language) == said


def test_every_number_has_words_of_its_own():
    for language, number in {**figures.NUMBER, **counting.NUMBER}.items():
        words = [number(n) for n in (*range(2000), *range(2000, 1000000, 997))]
        assert len(set(words)) == len(words) and not any(ch.isdigit() for w in words for ch in w), language


@pytest.mark.parametrize(("language", "line", "heard", "clear"), [
    ("en", "Quiet, he is sleeping.", "Quiet. He's sleeping.", True),
    ("en", "A cup of coffee is $4.50.", "A cup of coffee is four softies.", False),
    ("en", "15% off until September 5.", "Ten percent off until September the fifth.", False),
    ("de", "15 % Rabatt bis zum 5. September.", "Fifteen Prozent Rabatt bis zum fünften September.", False),
    ("de", "Eine Tasse Kaffee kostet 4,50 €.", "Eine Tasse Kaffee kostet 4,50 €", True),
    ("fr", "Ouvert de 8h00 à 21h30.", "Ouvert de haut et tous airs aux heures trente.", False),
    ("fr", "Une tasse de café à 190 euros.", "Une tasse de café à cent quatre-vingt-dix euros.", True),
    ("es", "Abrimos de 8:00 a 21:30.", "Abrimos de ocho a veintiuno treinta.", True),
    ("es", "Mira más de cerca.", "Mira mas de cerca", True),
    ("pt", "Uma xícara de café por 19 reais.", "uma xícara de café por dezanove reais", True),
    ("it", "Una tazza di caffè a 190 euro.", "Una tassa di caffè a mille novecento euro.", False),
    ("ja", "どんな天気でも温かいお茶を。", "どんな天気でも暖かいお茶を", True),
    ("ja", "静かに、彼は寝ています。", "他にクリマ仕業しています。", False),
    ("ja", "9月5日まで15%割引。", "9月1日まで十五パーセント割引。", False),
    ("ko", "9월 5일까지 15% 할인.", "구 월 오 일까지 십오 프로 할인.", True),
    ("ko", "영업시간은 8:00부터 21:30까지입니다.", "영업 시간은 팔 시부터 이십일 시 삼십 분까지입니다.", True),
    ("ko", "영업시간은 8:00부터 21:30까지입니다.", "영업 시간은 칠 시부터 이십일 시 삼십 분까지입니다.", False),
    ("zh", "9月5日前八五折优惠。", "挪业五日前八五折优惠。", False),
    ("zh", "一杯只要 190 卢布。", "一杯只要一百九十卢布。", True),
    ("zh", "一杯只要 190 卢布。", "一杯只要一百九十卢。", False),
    ("de", "Eine Tasse für 190 Rubel", "Eine Tasse für hundertneunzig Rubel.", True),
    ("fr", "Regarde de plus près.", "Regarde de plus.", False),
    ("pl", "15% zniżki do 5 września.", "Piętnaście procent zniżki do piątego września.", True),
    ("pl", "Cicho, on śpi.", "Czytaj on się.", False),
    ("tr", "Sizi sekizden yirmi bir otuza kadar bekliyoruz.", "Sizi sekizden 21-30'a kadar bekliyoruz.", True),
    ("tr", "Sizi sekizden yirmi bir otuza kadar bekliyoruz.", "21", False),
    ("hi", "हर मौसम में गरम चाय।", "हर मौसम में गरम चाय", True),
    # (64.12) the stand, 2026-12-14
    ("no", "En kopp kaffe koster 190 kroner.", "En kop kaffe koster hundre og ni ti kroner.", True),
    ("no", "Kom innom på vei til jobben.", "Kom inn om på veiten jobben.", True),
    ("no", "Regnjakken vår holder deg tørr.", "En viktigken vort holder det tør.", False),
    ("sw", "Kikombe cha kahawa ni shilingi 190.", "Kombechaka hawa ni shilingi miyamoya na tisini.", True),
    ("sw", "Kikombe cha kahawa ni shilingi 190.", "Kikombe cha kahawa ni shilingi elfu moja.", False)])  # fmt: skip
def test_a_reading_is_told_from_its_line_in_its_own_language(language, line, heard, clear):
    """What the recogniser of many languages (Qwen3-ASR) wrote of real readings on the stand, 2026-12-13."""
    assert (spoken.alike(line, heard, language) >= audio_cpp.CLEAR) is clear


@pytest.mark.parametrize(("line", "heard", "clear"), [
    ("ກາເຟຈອກລະ 19,000 ກີບ", "กาแฟจอกละหนึ่งหมื่นเก้าพันกิ๊บ", True),
    ("ເປີດ 8:00 ຫາ 21:30", "เปิดแปดมุม หาเสาเอ็ดมุม สามสิบนาที", True),
    ("ໂຄມໄຟເກົ່າຍັງສ່ອງແສງໃຫ້ຄົນເດີນທາງ", "โคมไฟเก่ายังส่องแสงให้คนเดินทาง", True),
    ("ເມືອງນອນຫຼັບໃນສາຍຝົນ", "เมืองนอนหลับในใส่ฝุ่น", True),
    ("ກາເຟສົດທຸກເຊົ້າ", "กาแฟสุทุกสั่ง", False),
    ("ກາເຟຈອກລະ 19,000 ກີບ", "กาแฟจอกละเก้าพันกีบ", False),
    ("ໂຄມໄຟເກົ່າຍັງສ່ອງແສງໃຫ້ຄົນເດີນທາງ", "เมืองนอนหลับในใส่ฝุ่น", False)])  # fmt: skip
def test_a_lao_line_is_told_by_the_thai_letters_heard_of_it(line, heard, clear):
    """64.12: no recogniser here writes Lao, and the one of many languages, told it is Thai, hears it: the letters of
    the two stand for the same sounds. Its real answers on the stand, 2026-12-14."""
    assert (spoken.alike(line, heard, "lo") >= audio_cpp.CLEAR_OF["lo"]) is clear, spoken.alike(line, heard, "lo")


def test_a_sign_is_as_long_as_it_is_read():
    """A line of Chinese is read at 5 signs a second, not at 12: counted as Russian letters, it was cut with its
    scene."""
    assert spoken.letters("靠近一点看") == 12 and spoken.letters("Look closer") == 11
    assert spoken.rate("zh") < spoken.rate("ja") < spoken.rate("ko") < spoken.rate("ru") == 1 < spoken.rate("de")


def test_the_director_writes_the_narrators_lines_in_the_language_chosen():
    """The storyboard's question names the language, as many characters a second as it is read at, and how its numbers
    are written: in figures where the hub puts them into words, in words of the language where it does not."""
    ask = lambda tongue="", **how: director.question("Ролик о лампе", 15, "wide", ["text"], False, say=True,  # noqa: E731
                                                     tongue=tongue, **how)[0]  # fmt: skip
    assert "in the language of the idea - a voice-over" in ask() and "at most 11 characters for each second" in ask()
    german = ask("de", figures=director.in_figures("qwen3-tts-1.7b", "de"))
    assert "in German, whatever language the idea is in - a voice-over" in german and "190 is 13 characters" in german
    signs = ask("zh", pace=spoken.rate("zh"), figures=director.in_figures("qwen3-tts-1.7b", "zh"))
    assert "at most 4 characters for each second" in signs and "write them in figures" in signs
    assert "190 is 13" not in signs  # three signs of Chinese, as it is written
    # every language of the narrator's but Russian: its years stay in figures, and this voice misreads them
    assert [t for t in tongues.NAMES if not director.in_figures("voxcpm2", t)] == ["ru"]
    unknown = ask("uk", figures=director.in_figures("voxcpm2", "uk"))  # an idea in a language no voice reads
    assert "write them out in words" in unknown

    system, prompt, form = director.says_question("Ролик о лампе", [("Гляди ближе.", 18), ("Чашка — 190 ₽", 12)], "ja",
                                                  figures=True)  # fmt: skip
    assert "read in Japanese" in system and "1. (about 18 characters) Гляди ближе." in prompt
    assert "2. (about 12 characters) Чашка — 190 ₽" in prompt and form.startswith('{"lines": ["...", "..."]')
    read = director.says_reader(["Гляди ближе.", "Чашка — 190 ₽"], "ja")
    told = lambda *lines: json.dumps({"lines": lines}, ensure_ascii=False)  # noqa: E731
    lines = ["もっと近くで見て。", "一杯190円です。"]
    assert read("Here: " + told(*lines)) == {"lines": lines}
    for wrong in ("no", told(lines[0]), told(lines[0], ""), told("Look", "A cup"), told(lines[0], "一杯1900円です。")):
        assert read(wrong) is None, wrong
    hours = "Von 8 bis 21:30 Uhr"
    assert director.says_reader(["С 8:00 до 21:30"], "")(told(hours)) == {"lines": [hours]}
    assert director.says_reader(["Чашка за 190 ₽"], "ja")(told("1杯190ルーブル")) is not None  # a cup is one cup
    assert "in Japanese, every number the same, in figures" in form
    for was, now, taken in (("Чашка за 1 900 ₽", "A cup is 1900 roubles", True),
                            ("Чашка за 1 900 ₽", "A cup is 190", False),
                            ("Чашка за сто девяносто", "A cup is 190 roubles", True),
                            ("Работаем круглосуточно", "We are open 24/7", True)):  # fmt: skip
        assert (director.says_reader([was], "en")(told(now)) is not None) is taken, (was, now)
    # Russian for a voice that misreads figures: words are asked for once more, then it is taken as it is
    read, figured = director.says_reader(["A cup — 190 ₽"], "ru", figures=False), told("Чашка — 190 рублей")
    assert read(figured) is None and read(figured) == {"lines": ["Чашка — 190 рублей"]}


def test_lines_too_long_for_their_film_are_asked_for_once_more():
    """64.11б, the live film of nine seconds: Greek, Thai, Finnish and Arabic lines did not fit by 1.5-2.8 s, and the
    price at the end was cut. What counts is how long they are said: «8:00–21:30» is 9 characters and 40 letters."""
    was = ["Ждём вас с 8:00 до 21:30.", "Чашка — 190 рублей."]
    told = lambda *lines: json.dumps({"lines": lines}, ensure_ascii=False)  # noqa: E731
    long = ["Σας περιμένουμε κάθε μέρα 8:00–21:30.", "Η κούπα κοστίζει 190 ρούβλια."]
    short = ["Ανοιχτά 8:00–21:30.", "Κούπα — 190 ρούβλια."]
    kept = []
    read = director.says_reader(was, "el", room=70, kept=kept)
    assert read(told(*long)) is None and kept == [long] and read(told(*short)) == {"lines": short}
    # no shorter, or no answer at all: what there was before is taken, the film says itself that it did not fit
    for second in (told(*long, "…"), "no", told("Κούπα", "Κούπα 191")):
        read = director.says_reader(was, "el", room=70)
        assert read(told(*long)) is None and read(second) == {"lines": long}
    assert director.says_reader(was, "el", room=150)(told(*long)) == {"lines": long}
    read = director.says_reader(was, "el", room=70)  # the second answer is the last one: long as it is, it is taken
    assert read("no") is None and read(told(*long)) == {"lines": long}


def test_a_line_put_into_another_language_has_the_room_it_is_read_in():
    """The live film of 2026-12-13, nine seconds: «8:00 - 21:30» is 9 characters as written and 37 as French says it -
    put into French by its written length, the narrator did not fit into the film by 2.3 s."""
    lines = ["Ждём вас. Свежий кофе.", "Ждём вас с 8:00 до 21:30.", "Чашка — 190 рублей."]
    room = lambda tongue, seconds=9, **how: director.says_room(  # noqa: E731
        lines, tongue, letters=11 * spoken.rate(tongue) * seconds, **{"figures": True, **how})  # fmt: skip
    french = room("fr")
    said = sum(french) + len(figures.said("8:00 21:30 190", "fr")) - len("8:00 21:30 190")
    assert said <= 11 * spoken.rate("fr") * 9 + 4 and french[0] < len(lines[0]) + 4
    assert sum(room("zh")) < sum(french) / 1.8 and room("fr", 20)[0] > 2 * french[0]
    assert room("pl", figures=False)[1] > 40  # its numbers are written in words: they are the line's length
    assert min(room("fr", 1)) >= 14  # a short phrase at least


def test_a_line_is_said_long_before_its_scene_rather_than_cut():
    """64.11б, the Greek film: its hours are four seconds long in a scene of three. A line begins a second and a half
    before its scene at most; where the film would cut the price after it - as soon as the line before has ended."""
    starts, longs = [0.0, 4.04, 7.08], [1.3, 4.2, 2.6]
    begins, over = director.laid(starts, longs, 9.0)
    assert begins == pytest.approx([0.15, 2.54, 6.99], abs=0.01) and over == pytest.approx(0.59, abs=0.01)
    begins, over = director.laid(starts, longs, 9.0, early=9.0)
    assert begins == pytest.approx([0.15, 1.95, 6.4], abs=0.01) and over < 0.01
    assert director.laid(starts, longs, 9.0, {1, 2}, early=9.0)[1] == pytest.approx(2.24, abs=0.01)  # mouths in frames


def test_subtitles_of_a_language_without_spaces_are_cut_into_phrases():
    """A line of Japanese is one «word»: it went across the whole frame and past its edges. It is cut by its width - a
    sign is as wide as two letters -, after a comma where there is one, no figure torn and no comma left to begin."""
    line = "営業時間は8:00から21:30までです、どんな天気でも温かいお茶を、あなたと大切な人のために毎日ご用意しています。"
    cues = ffmpeg.captions([(0.0, 8.0, line)], 60.0)
    assert len(cues) > 2 and "".join(words for *_at, words in cues) == line
    assert all(ffmpeg._wide(words) <= ffmpeg.CAPTION_CHARS for *_at, words in cues)
    rows = [words for *_at, words in cues]
    assert any(words.endswith("、") for words in rows) and not any(words[0] in "、。" for words in rows)
    assert not any(a[-1].isdigit() and b[0].isdigit() for a, b in itertools.pairwise(rows))
    assert cues[-1][1] == pytest.approx(8.0, abs=0.01)
    assert [words for *_at, words in ffmpeg.captions([(0, 2, "Hot tea in any weather.")], 9)] == [
        "Hot tea in any weather."]  # fmt: skip
    assert ",-1\n" in ffmpeg._ass([(0, 1, "قهوة ساخنة")], 640, 360) and ",-1\n" not in ffmpeg._ass(cues, 640, 360)


@pytest.mark.parametrize("before, after, left", [(0.4, 2.0, 1.2), (0.0, 0.1, 1.1)])
def test_the_quiet_around_a_reading_is_taken_off_and_its_words_are_whole(tmp_path, before, after, left):
    """Qwen3-TTS is silent for 0.4 s before the words and for up to 2 s after them: a film's lines did not fit into it
    (problem 284). What sounds stays sample for sample; a reading with little quiet stays as it was."""
    rate, path = 24000, tmp_path / "say.wav"
    quiet = lambda seconds: [0] * round(seconds * rate)  # noqa: E731
    words = [9000 if n // 40 % 2 else -9000 for n in range(rate)]
    with wave.open(str(path), "wb") as sound:
        sound.setparams((1, 2, rate, 0, "NONE", ""))
        sound.writeframes(array.array("h", quiet(before) + words + quiet(after)).tobytes())
    was = path.read_bytes()
    audio_cpp.without_edges(path)
    with wave.open(str(path), "rb") as sound:
        found = array.array("h", sound.readframes(sound.getnframes()))
    assert len(found) / rate == pytest.approx(left, abs=0.06) and [n for n in found if n] == words
    assert (path.read_bytes() == was) is (after < 0.15) and [p.name for p in tmp_path.iterdir()] == ["say.wav"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="no ffmpeg")
def test_a_pause_inside_a_line_that_does_not_fit_is_shortened(tmp_path):
    """64.11б, the films in Filipino and Danish: «Tasa — 190» had half a second of silence before the price, and the
    price was cut at the film's end. The words are as they were, a short pause between them too."""
    rate, path, program = 24000, tmp_path / "say.wav", Path(shutil.which("ffmpeg"))
    quiet = lambda seconds: [0] * round(seconds * rate)  # noqa: E731
    words = [9000 if n // 40 % 2 else -9000 for n in range(rate)]
    with wave.open(str(path), "wb") as sound:
        sound.setparams((1, 2, rate, 0, "NONE", ""))
        sound.writeframes(array.array("h", words + quiet(0.8) + words + quiet(0.2) + words).tobytes())
    ffmpeg.paced(program, path, tmp_path / "short.wav", 1.0, director.SAY_PAUSE_S)
    ffmpeg.paced(program, path, tmp_path / "fast.wav", 1.12)
    assert audio_cpp.sounds_until(tmp_path / "short.wav") == pytest.approx(3.45, abs=0.06)
    assert audio_cpp.sounds_until(tmp_path / "fast.wav") == pytest.approx(4.0 / 1.12, abs=0.06)
