"""
textnorm.py - Normalization of PDF text extracted from documents that use
Adobe Symbol-font encodings (private use area U+F000..U+F0FF).

Rationale: pdfplumber returns raw glyph codes when the PDF embeds a Symbol
font without a proper ToUnicode CMap. Example from NC OH1.1 p.8:

    "\uf074 u max\uf020\uf03d\uf020 0,94 Mpa"
    -> after normalization -> "τ u max = 0,94 Mpa"

Only verified mappings observed in the corpus are translated; unknown
private-use characters are left untouched so patterns never silently
match on corrupted data.
"""

# Verified against the 52-document corpus (glyph survey, OH1.1 + siblings).
SYMBOL_GLYPH_MAP = {
    0xF020: " ",   # space
    0xF026: "&",   # ampersand
    0xF028: "(",   # left paren
    0xF029: ")",   # right paren
    0xF02B: "+",   # plus
    0xF02D: "-",   # minus (hyphen)
    0xF02E: ".",   # period
    0xF02F: "/",   # slash
    0xF030: "0",   # digits 0-9
    0xF031: "1",
    0xF032: "2",
    0xF033: "3",
    0xF034: "4",
    0xF035: "5",
    0xF036: "6",
    0xF037: "7",
    0xF038: "8",
    0xF039: "9",
    0xF03A: ":",   # colon
    0xF03C: "<",   # less-than
    0xF03D: "=",   # equals
    0xF03E: ">",   # greater-than
    0xF041: "A",   # capital letters
    0xF042: "B",
    0xF043: "C",
    0xF044: "D",
    0xF045: "E",
    0xF046: "F",
    0xF047: "G",
    0xF048: "H",
    0xF049: "I",
    0xF04A: "J",
    0xF04B: "K",
    0xF04C: "L",
    0xF04D: "M",
    0xF04E: "N",
    0xF04F: "O",
    0xF050: "P",
    0xF051: "Q",
    0xF052: "R",
    0xF053: "S",
    0xF054: "T",
    0xF055: "U",
    0xF056: "V",
    0xF057: "W",
    0xF058: "X",
    0xF059: "Y",
    0xF05A: "Z",
    0xF061: "α",   # alpha
    0xF062: "β",   # beta
    0xF064: "γ",   # gamma
    0xF065: "δ",   # delta
    0xF066: "φ",   # phi (bar diameter notation)
    0xF067: "g",
    0xF068: "η",   # eta (fissuration coefficient)
    0xF06A: "θ",   # theta (biais / friction angle)
    0xF06B: "κ",   # kappa
    0xF06C: "λ",   # lambda
    0xF06D: "μ",   # mu (moment coefficient)
    0xF06E: "ν",   # nu
    0xF070: "π",   # pi
    0xF072: "ρ",   # rho
    0xF073: "σ",   # sigma (stress)
    0xF074: "τ",   # tau (shear stress)
    0xF077: "ω",   # omega
    0xF0B0: "°",   # degree
    0xF0B1: "±",   # plus-minus
    0xF0B4: "×",   # multiplication
    0xF0D7: "·",   # middle dot
    0xF0E0: "→",   # arrow
}

_TRANSLATION_TABLE = {
    ord(chr(code)): replacement for code, replacement in SYMBOL_GLYPH_MAP.items()
}


def normalize_symbol_font(text: str) -> str:
    """Replace Symbol-font private-use glyphs with their real characters."""
    if not text:
        return text
    return text.translate(_TRANSLATION_TABLE)
