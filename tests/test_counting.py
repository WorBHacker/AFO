"""64.11б (DirectorIssues, problem 285): hours, prices, shares and dates in the twenty languages one voice alone reads -
as they are said (common/counting.py), and a reading with another number told from its line (common/spoken.py)."""

import ctypes
import re
import sys

import pytest

from common import counting, figures, spoken, tongues
from hub import audio_cpp

SAID = {
    "ar": [
        ("نفتح من 8:00 إلى 21:30.", "نفتح من الثامنة صباحًا إلى التاسعة والنصف مساءً."),
        ("فنجان القهوة بـ 19 درهما.", "فنجان القهوة بتسعة عشر درهما."),
        ("خصم 15% حتى 5 سبتمبر.", "خصم خمسة عشر بالمئة حتى الخامس من سبتمبر."),
        ("حتى 9:30 م، ١٩٠ ر.س", "حتى التاسعة والنصف مساءً، مئة وتسعون ريالًا"),
    ],
    "da": [
        ("Vi har åbent fra 8:00 til 21:30.", "Vi har åbent fra klokken otte om morgenen til halv ti om aftenen."),
        ("En kop kaffe koster 19 kr.", "En kop kaffe koster nitten kroner."),
        ("kl. 8.00-21.30, 1 kop", "klokken otte om morgenen til halv ti om aftenen, 1 kop"),
        ("19,95 kr., siden 1995", "nitten kroner og femoghalvfems, siden nitten hundrede og femoghalvfems"),
        ("indtil den 5. september", "indtil den femte september"),
        ("kl. 18.45, kl. 20.10, kl. 12.00", "klokken kvart i syv om aftenen, klokken ti minutter over otte om aftenen, "
                                    "klokken tolv"),
    ],
    "el": [
        ("από τις 8:00 έως τις 21:30", "από τις οκτώ έως τις είκοσι μία και τριάντα"),
        ("καφές με 4,50 €, 3 κούπες", "καφές με τέσσερα ευρώ και πενήντα λεπτά, τρεις κούπες"),
        ("Έκπτωση 15% έως τις 23 Μαρτίου", "Έκπτωση δεκαπέντε τοις εκατό έως τις είκοσι τρεις Μαρτίου"),
    ],
    "fi": [
        ("Avoinna 8:00–21:30.", "Avoinna kahdeksasta aamulla puoli kymmeneen illalla."),
        ("Avoinna 8–20, klo 21.30 asti", "Avoinna kahdeksasta kahteenkymmeneen, kello puoli kymmeneen asti illalla"),
        ("Kahvi maksaa 4,50 €.", "Kahvi maksaa neljä euroa viisikymmentä."),
        ("15 %:n alennus 5. syyskuuta asti", "viidentoista prosentin alennus viidenteen syyskuuta asti"),
        ("klo 9.15", "kello yhdeksän viisitoista"),
    ],
    "he": [
        ("פתוחים מ-8:00 עד 21:30.", "פתוחים משמונה עד עשרים ואחת שלושים."),
        ("כוס קפה ב-19 שקלים, 3 כוסות", "כוס קפה בתשעה עשר שקלים, שלוש כוסות"),
        ("15% הנחה", "חמישה עשר אחוז הנחה"),
    ],
    "hi": [
        ("हम 8:00 से 21:30 बजे तक खुले हैं।", "हम आठ बजे से इक्कीस बजकर तीस मिनट तक खुले हैं।"),
        ("₹1,90,000, 190 रुपये", "एक लाख नब्बे हज़ार रुपये, एक सौ नब्बे रुपये"),
        ("5 सितंबर तक 15% की छूट।", "पाँच सितंबर तक पंद्रह प्रतिशत की छूट।"),
    ],
    "id": [
        ("Buka pukul 08.00-21.30.", "Buka pukul delapan sampai dua puluh satu tiga puluh."),
        ("Kopi Rp19.000, ke-5", "Kopi sembilan belas ribu rupiah, kelima"),
        ("Diskon 15%", "Diskon lima belas persen"),
    ],
    "km": [("ពីម៉ោង 8:00 ដល់ 21:30", "ពីម៉ោង ប្រាំបី ដល់ ម៉ោងម្ភៃមួយ សាមសិបនាទី"), ("1,900៛", "មួយពាន់ប្រាំបួនរយរៀល")],
    "lo": [("8:00 ຫາ 21:30", "ແປດໂມງ ຫາ ຊາວເອັດໂມງສາມສິບນາທີ"), ("19,000 ກີບ", "ໜຶ່ງໝື່ນເກົ້າພັນ ກີບ")],
    "ms": [
        ("dari 8:00 hingga 21:30", "dari pukul lapan hingga dua puluh satu tiga puluh"),
        ("kopi RM4.50", "kopi empat ringgit lima puluh sen"),
    ],
    "my": [
        ("8:00 မှ 21:30 အထိ", "ရှစ်နာရီ မှ နှစ်ဆယ့်တစ်နာရီသုံးဆယ်မိနစ် အထိ"),
        ("၁၉၀၀ ကျပ်", "တစ်ထောင့်ကိုးရာ ကျပ်"),
    ],
    "nl": [
        ("open van 8:00 tot 21:30 uur", "open van acht uur tot eenentwintig uur dertig"),
        ("€ 4,50, sinds 1995", "vier euro vijftig, sinds negentienhonderdvijfennegentig"),
    ],
    "no": [
        ("kl. 8.00–21.30, 21. mai", "klokken åtte om morgenen til halv ti om kvelden, tjueførste mai"),
        ("koster 190 kroner", "koster hundre og nitti kroner"),
        ("kl. 9:15, 13:00, 18:45", "klokken kvart over ni om morgenen, klokken ett om ettermiddagen, "
                                   "klokken kvart på sju om kvelden"),
    ],
    "pl": [
        ("Otwarte od 8:00 do 21:30.", "Otwarte od ósmej do dwudziestej pierwszej trzydzieści."),
        ("Kawa za 19 zł, ceny od 1 900 zł", "Kawa za dziewiętnaście złotych, ceny od tysiąca dziewięciuset złotych"),
        ("15% zniżki do 5 września", "piętnaście procent zniżki do piątego września"),
        ("22 zł, 2 kawy, tel. 500 600 700", "dwadzieścia dwa złote, 2 kawy, tel. pięć zero zero, sześć zero zero, "
                                             "siedem zero zero"),
    ],
    "sv": [
        ("från 8:00 till 21:30", "från klockan åtta på morgonen till halv tio på kvällen"),
        ("1 900 kr, 19,90 kr", "ettusen niohundra kronor, nitton kronor och nittio"),
        ("till den 5 september", "till den femte september"),
        ("7:01, 9:15, 20:50", "klockan en minut över sju på morgonen, klockan kvart över nio på morgonen, "
                              "klockan tio minuter i nio på kvällen"),
    ],
    "sw": [
        # the day begins at six in the morning; an hour with its part of the day is told so already
        ("kuanzia saa 8:00 hadi saa 21:30", "kuanzia saa mbili asubuhi hadi saa tatu na nusu usiku"),
        ("saa 2:00 asubuhi, shilingi 190", "saa mbili asubuhi, shilingi mia moja na tisini"),
        ("Punguzo la 15%", "Punguzo la asilimia kumi na tano"),
    ],
    "th": [
        # the day's own hours: by its numbers 21:30 is three times as long
        ("8:00 ถึง 21:30 น.", "แปดโมงเช้า ถึง สามทุ่มครึ่ง"),
        ("6:30, 13:00, 14:15, 17:00, 0:00", "หกโมงครึ่งตอนเช้า, บ่ายโมง, บ่ายสองโมงสิบห้านาที, ห้าโมงเย็น, เที่ยงคืน"),
        ("฿1,900, ลด 15%", "หนึ่งพันเก้าร้อยบาท, ลด สิบห้าเปอร์เซ็นต์"),
    ],
    "tl": [
        ("mula 8:00 hanggang 9:30 PM", "mula alas otso ng umaga hanggang alas nuwebe y medya ng gabi"),
        ("₱190, ika-5 ng Setyembre", "isang daan at siyamnapung piso, ikalima ng Setyembre"),
    ],
    "tr": [
        ("8:00'den 21:30'a kadar", "sekizden yirmi bir otuza kadar"),
        ("5 Eylül'e kadar %15 indirim", "beş Eylül'e kadar yüzde on beş indirim"),
        ("19,90 TL, 1.900 ₺", "on dokuz lira doksan, bin dokuz yüz lira"),
    ],
    "vi": [
        ("từ 8h00 đến 21h30", "từ tám giờ đến hai mươi mốt giờ ba mươi"),
        ("45.000đ, 1.900.000 ₫, 105", "bốn mươi lăm nghìn đồng, một triệu chín trăm nghìn đồng, một trăm linh năm"),
    ],
}  # fmt: skip


@pytest.mark.parametrize(("language", "line", "said"),
                         [(code, *pair) for code, pairs in SAID.items() for pair in pairs])  # fmt: skip
def test_the_figures_of_a_line_are_said_as_its_language_says_them(language, line, said):
    """Polish hours are ordinals in their case, Arabic and Filipino ones go by twelve with the part of the day, Swahili
    ones from six in the morning; money, shares and days of a month have their own words."""
    assert spoken.in_words(line, language) == said


def test_the_narrators_every_language_has_its_numbers():
    """Until now the director wrote the numbers of these twenty in words itself, and nothing checked them."""
    assert set(tongues.NAMES) == figures.KNOWN == {"ru", *figures.NUMBER, *counting.NUMBER} and set(SAID) == set(
        counting.TONGUES)  # fmt: skip
    for code in counting.TONGUES:
        line = spoken.in_words("8:00, 21:30, 15%, 190, 4.50 $, 1 234 567", code)
        assert not re.search(r"\d", line), (code, line)
        assert spoken.in_words("3D, A4, 24/7", code) == "3D, A4, 24/7"  # grown into a word, a code


def _windows_speller(language, rules):
    """Windows' own speller of numbers (ICU): it knows nothing of the tables here. None - this Windows has it not."""
    try:
        icu = ctypes.WinDLL("icu.dll")
    except (AttributeError, OSError):
        return None
    icu.unum_open.restype = ctypes.c_void_p
    icu.unum_open.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int32, ctypes.c_char_p, ctypes.c_void_p,
                              ctypes.c_void_p]  # fmt: skip
    icu.unum_format.argtypes = [ctypes.c_void_p, ctypes.c_int32, ctypes.c_wchar_p, ctypes.c_int32, ctypes.c_void_p,
                                ctypes.c_void_p]  # fmt: skip
    icu.unum_setTextAttribute.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p, ctypes.c_int32,
                                          ctypes.c_void_p]  # fmt: skip
    error, words = ctypes.c_int(0), ctypes.create_unicode_buffer(400)
    speller = icu.unum_open(5, None, 0, language.encode(), None, ctypes.byref(error))  # 5 - UNUM_SPELLOUT
    if not speller or error.value > 0:
        return None
    if rules:
        error.value = 0
        icu.unum_setTextAttribute(speller, 6, rules, len(rules), ctypes.byref(error))  # 6 - UNUM_DEFAULT_RULESET
        if error.value > 0:
            return None

    def say(number):
        error.value = 0
        icu.unum_format(speller, number, words, 400, None, ctypes.byref(error))
        return words.value

    return say


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' own speller")
@pytest.mark.parametrize(("language", "rules", "ours"), [
    ("nl", "", lambda n: counting._nl(n).replace("é", "e")),
    ("tr", "", counting.NUMBER["tr"]), ("th", "", counting.NUMBER["th"]),
    ("km", "", counting.NUMBER["km"]), ("da", "%spellout-cardinal-neuter", counting.NUMBER["da"]),
    ("sv", "%spellout-cardinal-neuter", counting.NUMBER["sv"]), ("fi", "", counting.NUMBER["fi"]),
    ("fi", "%spellout-cardinal-illative", lambda n: counting._fi(n, "een")),
    ("pl", "%spellout-cardinal-masculine", counting.NUMBER["pl"]),
    ("pl", "%spellout-cardinal-masculine-genitive", lambda n: counting._pl(n, True))])  # fmt: skip
def test_the_numbers_are_those_of_windows_own_speller(language, rules, ours):
    """The ten whose spelling there is letter for letter ours; the rest were held against it by hand (TechDoc.md,
    64.11б): it writes them otherwise - «εννενήντα», Lao by Thai letters - or joins them with other little words."""
    theirs = _windows_speller(language, rules)
    if theirs is None or theirs(21) == "21":
        pytest.skip("this Windows does not spell numbers in this language")
    bare = lambda words: "".join(ch for ch in words if ch not in " \u00ad\u200b")  # noqa: E731
    for number in (*range(1, 2000, 3), *range(2000, 1000000, 9973)):
        assert bare(ours(number)) == bare(theirs(number)), number


@pytest.mark.parametrize(("language", "line", "heard", "clear"), [
    ("pl", "Filiżanka kawy za 19 zł.", "Wilżanka kawy za dziewnastie złotych.", True),
    ("pl", "Otwarte od 8:00 do 21:30.", "Otwarte od ósmej do dwudziestej trzydzieści.", False),
    ("fi", "Olemme avoinna 8:00–21:30.", "Olemme avoinna kahdeksasta aamula puoli kymeneen illalla.", True),
    ("sv", "En kopp kaffe kostar 19 kr.", "En koppe kaffe kostar ni ton kronor.", True),
    ("da", "15 % rabat indtil den 5. september.", "20 procent rabat indtil den femte september.", False),
    ("da", "En kop kaffe koster 19 kr.", "En kop kaffe kostede ni kroner.", False),
    ("tr", "08:00 ile 21:30 arası açığız.", "8 ile 21 30 aras açız.", True),
    ("hi", "एक कप कॉफ़ी 190 रुपये।", "एक कप कॉफी एक सौ नबे रुपये", True),
    ("el", "Έκπτωση 15% έως τις 5 Σεπτεμβρίου.", "Εκπτωσι 15 της 100 εός της 5 Σεπτεμβρίου", True),
    ("el", "Έκπτωση 15% έως τις 5 Σεπτεμβρίου.", "Εκπτωσι δεκαπέντε την 10 Ιούνιο.", False),
    ("ar", "فنجان القهوة بـ 19 درهما.", "فنجان القهوة بتسعة عشر درهما.", True),
    # the voice said the line and went on with nobody's words
    ("id", "Secangkir kopi Rp19.000.", "secangkir kopi sembilan belas ribu rupiah saat kurimas", False),
    ("vi", "Giảm 15% đến ngày 5 tháng 9.", "giảm mười lăm đến ngày năm tháng chín", True)])  # fmt: skip
def test_a_recognisers_slip_is_told_from_a_wrong_number(language, line, heard, clear):
    """What Qwen3-ASR wrote of VoxCPM2's readings on the stand, 2026-12-13: it spells the long numbers of these
    languages its own way. The reading is wrong when another number is nearer to what was heard."""
    assert (spoken.alike(line, heard, language) >= audio_cpp.CLEAR) is clear


def test_another_number_in_a_line_is_heard_in_every_language():
    for code, pairs in SAID.items():
        for line in (pair[0] for pair in pairs):
            assert spoken.alike(line, spoken.in_words(line, code), code) == 1.0, (code, line)
            for was, now in (("21:30", "20:30"), ("8:00", "9:00"), ("15", "50"), ("190", "109"), ("19", "90")):
                wrong = re.sub(rf"(?<!\d){was}(?!\d|[.,]\d{{3}})", now, line)
                if wrong != line and spoken.in_words(wrong, code) != spoken.in_words(line, code):
                    assert spoken.alike(line, spoken.in_words(wrong, code), code) < audio_cpp.CLEAR, (code, line, now)
