"""Design tokens (D36): colours for a dark and a light theme, radii, sizes, fonts. One place for the QML colours
(app/ui/theme.py) and the message HTML (render.py).

Both themes follow the same rules (Design.md, Д1.1: «Ночь» and «День» from the user's plum-grey #1B1822, lavender
and cream #F3EDE2). Every lavender and violet is one of the user's twelve Pantone TCX colours (Design.md, Д12: «из
этих цветов мы должны брать, а не рандомно»), a pale one that colour thinned by the ground (the share is given), the
light theme's words 5 % darker than theirs (Qt's darker(105)) to keep 4.5:1. Warm, not cool; edges are 1px
hairlines, not shadows; every word reads at 4.5:1 on each ground it stands on, a row under the mouse and a chosen one
too (tests/test_ui_bounds.py).
- dark: no pure black (#000 smears when scrolling on many panels); surfaces step up in lightness:
  window < panels < cards and inputs, code a step below the card it is on; the main button is lavender with words in
  the window's colour - white and cream do not read on it
- light: the content area a warm light grey, panels a step darker, cards and inputs a warm white, code a step below;
  the lavender darker, so that it reads on the light grounds

`current()` is the palette in use; app/ui/theme.py switches it, and whatever shows HTML renders it again.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass

# The user's twelve Pantone TCX colours (Design.md, Д12; values from their table): every lavender and violet of the
# window is one of them, or one of them thinned by the ground, or (the light theme's words) 5 % darker
PANTONE = {
    "14-3612": "#c5afd5",
    "14-3710": "#bdb3ce",
    "14-3812": "#bdb1d5",
    "15-3620": "#ba9ece",
    "15-3817": "#b1a3d4",
    "16-3815": "#a791bf",
    "16-3823": "#9a8fc7",
    "17-3725": "#9b83bf",
    "17-3730": "#8876b2",
    "17-3834": "#7e6eaf",
    "18-3737": "#6c5599",
    "18-3840": "#6458a2",
}


@dataclass(frozen=True)
class Palette:
    name: str
    dark: bool
    # surfaces
    window: str  # window background
    panel: str  # side panel
    popup: str  # menus, drop-down lists, tooltips
    card: str  # message cards, inputs, buttons
    card_hover: str
    # the row under the mouse (Design.md, Д1.9): a see-through layer over whatever the row lies on - the window, a
    # panel, the glass, a card, a dialog's frozen glass - seen on each at 1.1:1 at least, its words at 4.5:1
    item_hover: str
    item_selected: str
    # a row of choices (Design.md, Д1.8): the options lie on a track, a step below whatever it stands on; the chosen
    # one is a light plate on it - words on both read at 4.5:1 on every ground the row stands on
    segment_track: str
    segment_on: str
    code_bg: str  # code body, a step below the card
    code_head: str  # code header
    # lines; Qt's HTML takes no rgba, so the card's hairline also comes pre-blended
    hairline: str
    hairline_strong: str
    hairline_on_card: str
    scroll_handle: str
    scroll_handle_hover: str
    scrim: str  # the dimmed window behind a dialog or a sheet
    scrim_strong: str  # behind a picture opened whole
    # the window's ground (app/ui/ground.py, Д1.2): the soft spots' colour and how much of it at their middle - on the
    # window's top edge, where no rows lie; each theme the most its faint words allow there (4.5:1 bare, Д1.2б)
    spot: str
    # a spot among the side panel's rows (its upper part and its foot): faint words on a lit row (item_hover) over
    # the glass over it still read at 4.5:1 (Д1.2б, Д1.9)
    spot_rows: str
    glass: str  # the side panel over that ground: the ground shows through (Д1.3)
    # the side panel over the desktop (Design.md, Д15.1): its tint over the system's own glass - what lies behind the
    # window, blurred; how much of it shows is the person's slider (Theme.glass), so no alpha here. The main words read
    # on it at 4.5:1 at every share over any colour behind the window, the softer ones at the usual 35 % (its test)
    desk_glass: str
    glass_edge: str  # the glass's light edge at its top
    frost_dim: str  # a dialog's frozen glass (Д1.4): the window under it, blurred, first dimmed with this
    frost: str  # then tinted with the popup's colour - its words read over white as over black
    # liquid glass (Design.md, Д13, Д15.7): drawn by graphics it is see-through by the person's share, its brightness -
    # in linear light - kept in this band all over it: every colour of words (faint drawn as muted) reads at 4.5:1
    # on it over any colour under it, on a row under the mouse and on a row of choices (test_ui_bounds)
    liquid_band: tuple[float, float]
    # past the usual share the glass may be brighter (Д15.14; the user, 2026-12-11, with the slider at its end:
    # «вообще эффекта стекла не видно цвета обекта под ним»): the band widens from the usual share to the
    # slider's end, where it is this one - the main words (text, text_soft) still read at 4.5:1 on it, the muted
    # and the coloured ones at 3:1. More see-through is the person's own choice; up to the usual share - as before
    liquid_band_wide: tuple[float, float]
    # how much more colourful than it is the picture under the glass is drawn (Д15.14): blurred hard and dimmed
    # into the band, a thing's colour was all but gone; its brightness - what words are read against - is not
    # changed by this
    liquid_vivid: float
    # liquid glass's own light (Д15.2): this much towards white at its top, none at its bottom - the glass is seen
    # over a flat ground too; with it the glass's own colour still lies in the band
    liquid_sheen: float
    # the light liquid glass's edge catches (Д15.7; the user, 2026-12-10: «мне нужно именно перегебание света как у
    # мака»): within a few points of the edge, where no word stands - added in linear light where the edge faces the
    # light and on the far side, a shade of a third of it just inside the edge
    liquid_gleam: float
    # a glass button (Design.md, Д15.3; the user's word, 2026-12-10: «все кнопки тоже должен быть из стекла»): a lit
    # glass shape - its see-through fill at the top and at the bottom, over whatever the button lies on. The words of
    # a button read on both at 4.5:1 on every ground of the window, under the mouse too (test_ui_bounds)
    glass_button: str
    glass_button_low: str
    # a bead of glass (Д15.7: a button, a chosen plate, a knob - Bead.qml): how strong the light along its rim is at
    # its brightest, up and to the left; the sides between get a fifth of it
    bead_gleam: float
    # a switch's knob (Д15.8, OnOff.qml): a light drop of glass on its track, lighter at its top than at its
    # bottom, the same in both states - as a Mac's; on its way it clears, the track's colour seen through it
    knob: str
    knob_low: str
    knob_shade: str  # its shade on the track, a point lower
    # text
    text: str
    text_soft: str  # long-form answer text
    muted: str  # secondary text, reasoning
    faint: str  # placeholders, footers, small headings: still 4.5:1 on the window, panels and cards
    link: str
    inline_code_bg: str
    # accents and states
    accent: str  # words, icons and lines on the surfaces
    accent_fill: str  # the ground of a primary button: on_accent reads on it at 4.5:1
    accent_hover: str  # that ground under the mouse
    on_accent: str
    selection: str
    find_match: str  # every match of the editor's find on screen (14.3), behind the text
    find_current: str  # the selected one
    ok: str
    warn: str
    error: str
    error_line: str
    # the living elements' many colours (Design.md, Д10.3б, Д10.5б; the user's choice: as in their examples) - pink to
    # violet round the wheel: the dots of a wait, the glowing figure's light
    rainbow: tuple[str, ...]
    # the glowing figure's light (Д10.5в, the user's own figure: their tokens) - warm, haze, cool, violet, cyan
    prism: tuple[str, ...]
    code_styles: tuple[str, ...]  # Pygments styles, the first one installed is used


DARK = Palette(  # «Ночь» (Design.md, Д1.1): plum-grey, lavender, cream - the user's three colours
    name="dark",
    dark=True,
    window="#1b1822",
    panel="#211d29",
    popup="#251f2e",
    card="#262130",
    card_hover="#2c2638",
    item_hover="rgba(243, 237, 226, 0.045)",
    item_selected="#2f2a46",  # Pantone 18-3840 #6458A2 at 0.28 on the window
    segment_track="rgba(10, 8, 14, 0.35)",
    segment_on="#403752",
    code_bg="#16131c",
    code_head="#1d1924",
    hairline="rgba(243, 237, 226, 0.08)",
    hairline_strong="rgba(243, 237, 226, 0.16)",
    hairline_on_card="#3a3443",
    scroll_handle="rgba(243, 237, 226, 0.12)",
    scroll_handle_hover="rgba(243, 237, 226, 0.24)",
    scrim="rgba(10, 8, 14, 0.55)",
    scrim_strong="rgba(10, 8, 14, 0.75)",
    spot="rgba(177, 163, 212, 0.14)",  # Pantone 15-3817 #B1A3D4
    spot_rows="rgba(177, 163, 212, 0.11)",
    glass="rgba(33, 29, 41, 0.45)",
    desk_glass="#1b1822",  # the window's own colour: the panel's #211d29 left the main words 4.50 at 60 %, on a lit row
    glass_edge="rgba(243, 237, 226, 0.06)",
    frost_dim="rgba(0, 0, 0, 0.8)",
    frost="rgba(37, 31, 46, 0.78)",
    liquid_band=(0.0, 0.033),  # no brighter than 52 of 255 (0.035 is the edge: muted on a row under the mouse, 4.5)
    # no brighter than 75 of 255: text 6.7, text_soft 5.4, muted 3.3, accent 3.4 (0.075 left a glass button's softer
    # words under the mouse 4.48 over white)
    liquid_band_wide=(0.0, 0.07),
    liquid_vivid=2.4,
    liquid_sheen=0.045,  # «Ночь»'s glass is all but the window's colour: over a flat ground it was not seen (244)
    liquid_gleam=0.1,
    glass_button="rgba(243, 237, 226, 0.06)",  # 0.085 left a «dangerous» button's words 4.2 on liquid glass over white
    glass_button_low="rgba(243, 237, 226, 0.02)",
    bead_gleam=0.5,
    knob="#f3ede2",
    knob_low="#d6cfc4",
    knob_shade="rgba(0, 0, 0, 0.35)",
    text="#f3ede2",
    text_soft="#ddd6cb",
    muted="#ada5b8",
    faint="#9a92a6",
    link="#bdb1d5",  # Pantone 14-3812
    inline_code_bg="#2b243a",  # Pantone 18-3737 #6C5599 at 0.2 on the window
    accent="#b1a3d4",  # Pantone 15-3817
    accent_fill="#b1a3d4",
    accent_hover="#c5afd5",  # Pantone 14-3612
    on_accent="#1b1822",
    selection="#473e6f",  # Pantone 18-3840 at 0.6 on the window
    find_match="rgba(226, 181, 107, 0.25)",
    find_current="rgba(226, 181, 107, 0.55)",
    ok="#86c99b",
    warn="#e2b56b",
    error="#f0a07e",
    error_line="rgba(240, 160, 126, 0.45)",
    rainbow=("#ff5fa2", "#ff8a4c", "#ffd447", "#a6e05a", "#3fd99a", "#3cc8f0", "#6f8dff", "#b07bff"),
    prism=("#f0a26e", "#7fa29c", "#3e7fb4", "#8a6fd1", "#8fe3ff"),
    code_styles=("github-dark", "monokai"),
)

LIGHT = Palette(  # «День»: the same build, warm and light; the lavender darker so that it reads on light grounds
    name="light",
    dark=False,
    window="#f6f2ec",
    panel="#eee8e0",
    popup="#fffdf9",
    card="#fffdf9",
    card_hover="#f4efe8",
    item_hover="rgba(35, 31, 41, 0.07)",
    item_selected="#e0d5e2",  # Pantone 14-3612 #C5AFD5 at 0.44 on the window
    segment_track="rgba(35, 31, 41, 0.12)",
    segment_on="#ffffff",
    code_bg="#f3eee7",
    code_head="#ece6dd",
    hairline="rgba(35, 31, 41, 0.08)",
    hairline_strong="rgba(35, 31, 41, 0.16)",
    hairline_on_card="#ebe5dd",
    scroll_handle="rgba(35, 31, 41, 0.18)",
    scroll_handle_hover="rgba(35, 31, 41, 0.32)",
    scrim="rgba(35, 31, 41, 0.22)",
    scrim_strong="rgba(35, 31, 41, 0.55)",
    # the night's lavender, its own strength: the dark lavender of Д1.2 at 11 % was grey and all but unseen (З41: ΔE 4
    # through the glass at the middle); this one ΔE 7 - as much as a row of choices on the glass over it allows, its
    # muted words at 4.5:1 (38 % would leave faint words 4.5:1 bare, but those 4.4)
    spot="rgba(177, 163, 212, 0.32)",  # Pantone 15-3817 #B1A3D4
    spot_rows="rgba(177, 163, 212, 0.22)",
    glass="rgba(238, 232, 224, 0.45)",
    desk_glass="#ffffff",  # white, not the glass's cream: over a dark desktop that leaves links and the accent less
    glass_edge="rgba(255, 255, 255, 0.7)",
    frost_dim="rgba(255, 255, 255, 0.65)",
    frost="rgba(255, 253, 249, 0.72)",
    liquid_band=(0.8, 1.0),  # no darker than 231 of 255 (0.793 is the edge)
    liquid_band_wide=(0.5, 1.0),  # no darker than 188 of 255: text 6.9, text_soft 5.5, muted 3.14, accent 3.04
    liquid_vivid=2.4,
    liquid_sheen=0.0,  # white already
    liquid_gleam=0.35,  # on white a light is not seen: its shade is
    glass_button="rgba(255, 255, 255, 0.85)",
    glass_button_low="rgba(35, 31, 41, 0.04)",  # a shade: on a white card a lighter bottom would not be seen at all
    bead_gleam=0.9,
    knob="#ffffff",
    knob_low="#ece9f0",
    knob_shade="rgba(35, 31, 41, 0.22)",
    text="#231f29",
    text_soft="#35303d",
    muted="#5a5364",
    faint="#625b6d",
    link="#675192",  # Pantone 18-3737 #6C5599, 5 % darker
    inline_code_bg="#e8e2e6",  # Pantone 14-3812 #BDB1D5 at 0.25 on the window
    accent="#5f549a",  # Pantone 18-3840 #6458A2, 5 % darker
    accent_fill="#6458a2",  # Pantone 18-3840
    accent_hover="#6c5599",  # Pantone 18-3737
    on_accent="#ffffff",
    selection="#dbd3e5",  # Pantone 14-3812 at 0.55 on the card
    find_match="rgba(255, 196, 0, 0.35)",
    find_current="rgba(255, 150, 0, 0.55)",
    ok="#1a6b34",
    warn="#7a5300",
    error="#a03e17",
    error_line="rgba(160, 62, 23, 0.45)",
    rainbow=("#d6246e", "#d9601c", "#b88a00", "#5f9e1a", "#14955f", "#0b8fbf", "#3d5fe0", "#7d43d6"),
    prism=("#d9783e", "#4f8a82", "#2f6a9e", "#6a4fc0", "#1f9fd0"),  # deeper, to read on cream
    code_styles=("xcode", "default"),
)

PALETTES = {p.name: p for p in (DARK, LIGHT)}
_current = DARK


def current() -> Palette:
    return _current


def use(palette: Palette) -> None:
    global _current
    _current = palette


# sizes (Design.md, Д0.2): every radius, font size, gap between items and move of the window takes its number from
# here by name, through Theme (app/ui/theme.py) - the look changes in one place. The steps go from the smallest up;
# a round end is height / 2 in the QML itself, not a name.
RADII = {"xs": 3, "sm": 4, "md": 10, "lg": 14, "xl": 20}  # md - buttons and fields, lg - cards, xl - dialogs (Д1.1)
# px; "display" - a number large in its place: the work's percent in the orb (Д10.1); "xxs" - the kind written on a
# file's icon (Д10.7)
FONT_SIZES = {
    "xxs": 8,
    "xs": 11,
    "sm": 12,
    "md": 13,
    "lg": 14,
    "xl": 16,
    "xl2": 18,
    "xl3": 20,
    "xl4": 22,
    "xl5": 24,
    "display": 34,
}
# px between the items of a row or a column
GAPS = {"hair": 1, "xxs": 2, "xs": 4, "sm": 6, "md": 8, "lg": 10, "xl": 12, "xl2": 14, "xl3": 16, "xl4": 18,
        "xl5": 28}  # fmt: skip
# ms (Д1.5): a hover or a press, a menu or a sheet, a window; (Д10.0) a word changed letter by letter, the step
# between its letters or between rows coming one after another, particles gathering into a shape; (Д15.8) what was
# made coming into sight from under the dots of its making - the 0.4 s of the user's example; (Д15.9) the empty
# Studio's particles falling together into the ball of the work that begins
MOVES = {"fast": 120, "normal": 200, "slow": 320, "morph": 330, "stagger": 30, "gather": 600, "reveal": 400,
         "fall": 900, "wave": 1100}  # fmt: skip
# SpringAnimation's spring and damping (Д10.0): "soft" - what comes and settles (the orb's particles, a fan of
# cards), "bouncy" - what is pressed and springs back. Less motion asked: the Behavior that holds one is off
SPRINGS = {"soft": {"spring": 3.0, "damping": 0.35}, "bouncy": {"spring": 5.0, "damping": 0.18}}
# px (Д3.4): two sizes of windows instead of eleven widths - the usual one (and the inspector on the right), the wide
WINDOWS = {"normal": 640, "wide": 1000}
SIZES = {"radius": RADII, "font": FONT_SIZES, "gap": GAPS, "move": MOVES, "window": WINDOWS}  # Theme gives QML, by name

# shape
SCROLLBAR = 6  # px, flat, no arrow buttons
LINE_HEIGHT = "140%"

# fonts: the first one installed wins (Inter or JetBrains Mono are picked up once installed). On Windows the window's
# words are in Windows' own Segoe UI (Design.md, Д15.12: the user chose it by eye, 2026-12-11 - «вариант В чётче»,
# the same words drawn three ways on their screen); Inter, that comes with the app, is the others' and the next here
UI_FONTS = [*(["Segoe UI"] if sys.platform == "win32" else []), "Inter", "Geist", "Segoe UI Variable Text", "Segoe UI"]
MONO_FONTS = ["JetBrains Mono", "Cascadia Code", "Cascadia Mono", "Consolas"]
UI_POINT_SIZE = 10
MONO_POINT_SIZE = 10


def css_font_list(families: list[str], generic: str) -> str:
    return ", ".join(f"'{f}'" for f in families) + f", {generic}"


MONO_CSS = css_font_list(MONO_FONTS, "monospace")
