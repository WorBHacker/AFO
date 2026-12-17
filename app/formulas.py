"""A model's formulas as the chat shows them (Design.md, Д16.1). LaTeX between \\( \\), \\[ \\], $ $ and $$ $$ was cut
by Markdown into «( 12537 ÷ 3 = 4179 )»: its backslashes eaten, «3^4» as typed. Now a formula reads as on paper, in
the HTML Qt's rich text draws: a power raised and an index lowered (<sup>, <sub>), a fraction with a slash, a root
with √, Greek letters and signs as their own characters, a letter in italics as in a book. No library: Qt draws no
MathML, and a command this does not know is shown by its name, without its backslash. No Qt here."""

from __future__ import annotations

import html
import re

SIGNS = {
    "times": "×", "div": "÷", "cdot": "·", "ast": "∗", "star": "⋆", "pm": "±", "mp": "∓",
    "le": "≤", "leq": "≤", "leqslant": "≤", "ge": "≥", "geq": "≥", "geqslant": "≥", "ne": "≠", "neq": "≠",
    "approx": "≈", "sim": "∼", "simeq": "≃", "cong": "≅", "equiv": "≡", "propto": "∝", "ll": "≪", "gg": "≫",
    "lt": "<", "gt": ">", "infty": "∞", "partial": "∂", "nabla": "∇", "emptyset": "∅", "varnothing": "∅",
    "sum": "∑", "prod": "∏", "coprod": "∐", "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
    "in": "∈", "notin": "∉", "ni": "∋", "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "setminus": "∖", "forall": "∀", "exists": "∃", "nexists": "∄",
    "neg": "¬", "lnot": "¬", "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨", "oplus": "⊕", "otimes": "⊗",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "gets": "←", "leftrightarrow": "↔", "Rightarrow": "⇒",
    "implies": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔", "iff": "⇔", "mapsto": "↦", "uparrow": "↑",
    "downarrow": "↓", "longrightarrow": "⟶", "Longrightarrow": "⟹", "ldots": "…", "dots": "…", "cdots": "⋯",
    "vdots": "⋮", "ddots": "⋱", "circ": "∘", "bullet": "•", "degree": "°", "angle": "∠", "perp": "⊥",
    "parallel": "∥", "mid": "∣", "prime": "′", "hbar": "ℏ", "ell": "ℓ", "Re": "ℜ", "Im": "ℑ", "aleph": "ℵ",
    "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉", "lbrace": "{",
    "rbrace": "}", "vert": "|", "Vert": "‖", "backslash": "\\", "percent": "%",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ",
    "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω", "Gamma": "Γ", "Delta": "Δ",
    "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ",
    "Omega": "Ω",
}  # fmt: skip
FUNCTIONS = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh", "coth",
             "log", "ln", "lg", "exp", "lim", "limsup", "liminf", "max", "min", "sup", "inf", "det", "gcd", "lcm",
             "deg", "dim", "ker", "arg", "Pr", "hom", "mod", "bmod"}  # fmt: skip
ACCENTS = {"hat": "̂", "widehat": "̂", "bar": "̄", "overline": "̅", "vec": "⃗",
           "dot": "̇", "ddot": "̈", "tilde": "̃", "widetilde": "̃", "acute": "́",
           "grave": "̀", "check": "̌", "breve": "̆", "underline": "̲"}  # fmt: skip
EVERY_LETTER = {"overline", "underline"}  # a line over (under) the whole: on each letter
DOUBLE = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "P": "ℙ", "H": "ℍ"}
TEXT = {"text", "textrm", "textnormal", "textup", "mbox", "hbox", "textsf", "texttt"}  # words, not a formula
UPRIGHT = {"mathrm", "operatorname", "mathsf", "mathtt", "rm"}
BOLD = {"mathbf", "boldsymbol", "bm", "textbf"}
AS_IS = {"mathcal", "mathscr", "mathfrak", "mathit", "textit", "boxed", "displaylimits"}
SIZES = {"left", "right", "middle", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr",
         "Biggl", "Biggr", "displaystyle", "textstyle", "scriptstyle", "scriptscriptstyle", "limits", "nolimits",
         "nonumber", "notag"}  # fmt: skip
SPACES = {",": " ", ":": " ", ">": " ", ";": " ", "!": "", " ": " ", "quad": " ",
          "qquad": "  ", "enspace": " ", "thinspace": " "}  # fmt: skip
OPEN = {"pmatrix": "(", "bmatrix": "[", "Bmatrix": "{", "vmatrix": "|", "Vmatrix": "‖", "cases": "{ "}
CLOSE = {"pmatrix": ")", "bmatrix": "]", "Bmatrix": "}", "vmatrix": "|", "Vmatrix": "‖"}
_TAG = re.compile(r"<[^>]+>")
_ONE = re.compile(r"[\w.,′]+")  # a number or a word: a fraction's part with no brackets


def plain(html_text: str) -> str:
    return html.unescape(_TAG.sub("", html_text))


def _whole(part: str) -> str:
    """A fraction's or a root's part: as it is when it is one number or word, else in brackets - «(a + b)/2»."""
    text = plain(part)
    return part if len(text) <= 1 or _ONE.fullmatch(text) else f"({part})"


class _Reader:
    def __init__(self, source: str) -> None:
        self.s = source
        self.i = 0
        self.upright = 0

    def html(self, until: str = "") -> str:
        out: list[str] = []
        while self.i < len(self.s):
            if until and self.s[self.i] == until:
                self.i += 1
                break
            out.append(self.atom())
        return "".join(out)

    def spaces(self) -> None:
        while self.i < len(self.s) and self.s[self.i].isspace():
            self.i += 1

    def atom(self) -> str:
        s, c = self.s, self.s[self.i]
        if c == "\\":
            return self.command()
        self.i += 1
        if c == "{":
            return self.html("}")
        if c in "^_":
            self.spaces()
            if self.i >= len(s):
                return html.escape(c)
            tag = "sup" if c == "^" else "sub"
            return f"<{tag}>{self.atom()}</{tag}>"
        if c.isspace():  # a run of spaces as one: the formula keeps the spaces it was written with
            self.spaces()
            return " "
        if c.isascii() and c.isalpha():
            return c if self.upright else f"<i>{c}</i>"
        return {"}": "", "&": " ", "~": " ", "'": "′", "-": "−", "*": "∗"}.get(c, html.escape(c))

    def arg(self) -> str:
        """A command's argument: a group in braces or the one thing after it."""
        self.spaces()
        return self.atom() if self.i < len(self.s) else ""

    def raw(self) -> str:
        """A group's text as it was written: words of \\text{…}, an environment's name."""
        self.spaces()
        if self.i >= len(self.s):
            return ""
        if self.s[self.i] != "{":
            self.i += 1
            return self.s[self.i - 1]
        depth, start = 0, self.i + 1
        while self.i < len(self.s):
            depth += {"{": 1, "}": -1}.get(self.s[self.i], 0)
            self.i += 1
            if depth == 0:
                return self.s[start : self.i - 1]
        return self.s[start:]

    def command(self) -> str:
        s = self.s
        self.i += 1
        if self.i >= len(s):
            return "\\"
        c = s[self.i]
        if not c.isalpha():
            self.i += 1
            if c == "\\":
                return "<br/>"
            return SPACES.get(c, html.escape({"|": "‖"}.get(c, c)))
        start = self.i
        while self.i < len(s) and s[self.i].isalpha():
            self.i += 1
        name = s[start : self.i]
        if self.i < len(s) and s[self.i] == "*":  # \operatorname*, \begin{align*}: the same here
            self.i += 1
        if name in SIGNS:
            return html.escape(SIGNS[name])
        if name in FUNCTIONS:
            return name
        if name in SPACES:
            return SPACES[name]
        if name in SIZES:
            self.spaces()
            if name in ("left", "right", "middle") and self.i < len(s) and s[self.i] == ".":
                self.i += 1  # «\left.» - no bracket
            return ""
        if name in ("frac", "dfrac", "tfrac", "cfrac"):
            top, bottom = self.arg(), self.arg()
            return f"{_whole(top)}/{_whole(bottom)}"
        if name == "sqrt":
            self.spaces()
            index = ""
            if self.i < len(s) and s[self.i] == "[":
                self.i += 1
                index = self.html("]")
            return (f"<sup>{index}</sup>" if index else "") + "√" + _whole(self.arg())
        if name in ("binom", "dbinom", "tbinom"):
            n, k = self.arg(), self.arg()
            return f"C({n}, {k})"
        if name in ACCENTS:
            return self.accent(self.arg(), name)
        if name in TEXT:
            return html.escape(self.raw())
        if name in UPRIGHT:
            self.upright += 1
            try:
                return self.arg()
            finally:
                self.upright -= 1
        if name in BOLD:
            return f"<b>{self.arg()}</b>"
        if name in AS_IS:
            return self.arg()
        if name == "mathbb":
            return html.escape("".join(DOUBLE.get(ch, ch) for ch in self.raw()))
        if name in ("begin", "end"):
            kind = self.raw().rstrip("*")
            return html.escape((OPEN if name == "begin" else CLOSE).get(kind, ""))
        if name in ("overset", "stackrel", "underset"):
            mark, base = self.arg(), self.arg()
            tag = "sub" if name == "underset" else "sup"
            return f"{base}<{tag}>{mark}</{tag}>"
        if name == "not":
            return self.arg() + "̸"
        if name in ("label", "color"):
            self.raw()
            return ""
        if name == "textcolor":
            self.raw()
            return self.arg()
        if name == "tag":
            return f" ({html.escape(self.raw())})"
        if name == "pmod":
            return f" (mod {self.arg()})"
        return html.escape(name)

    def accent(self, part: str, name: str) -> str:
        mark, text = ACCENTS[name], plain(part)
        if name in EVERY_LETTER and len(text) > 1:
            return html.escape("".join(ch + mark for ch in text))
        if part.endswith("</i>"):  # the mark inside the letter's italics: else it stands apart from it
            return part[:-4] + mark + "</i>"
        return part + mark


def to_html(latex: str) -> str:
    """The formula's text as rich-text HTML (escaped: what the model wrote is never taken as HTML)."""
    out = _Reader(latex.strip()).html()
    return out.replace("</i><i>", "").replace("<sup></sup>", "").replace("<sub></sub>", "")
