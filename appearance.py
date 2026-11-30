from dataclasses import dataclass


@dataclass(frozen=True)
class Appearance:
    title: str
    bg: str
    panel: str
    field: str
    raised: str
    border: str
    text: str
    muted: str
    accent: str
    ink: str
    selection: str
    success: str
    error: str
    display_font: str


APPEARANCES = {
    "astral": Appearance("Astral Gold", "#191221", "#201628", "#261B31", "#392746", "#644776",
                         "#FFF1D8", "#C5A6D1", "#FFBB59", "#2A1608", "#473025", "#91D7AC",
                         "#FFACA4", "Georgia"),
    "journal": Appearance("Quest Journal", "#102329", "#132D32", "#17383D", "#204C4D", "#4B797A",
                          "#FFF1D0", "#B7CEBF", "#70D5BA", "#092A2A", "#245952", "#B1E5B8",
                          "#FFC6B3", "Georgia"),
    "graphite": Appearance("Graphite HUD", "#11151D", "#171D29", "#202737", "#2C3850", "#4B5875",
                            "#F1F4FC", "#ABB8D2", "#8AA8FF", "#0C1633", "#334977", "#8DE0D0",
                            "#FFAEBB", "Segoe UI"),
}

PAPER = "#F0DFB8"
PAPER_INK = "#162F33"
PAPER_MUTED = "#52605A"
PAPER_RULE = "#AC9A76"
PAPER_SELECTION = "#C5DAC1"
PAPER_ACCENT = "#246457"
PAPER_HIGHLIGHT = "#F8EBCF"


class Theme:
    font = "Segoe UI"

    def __init__(self):
        self.select("astral")

    def select(self, key):
        self.key = key if isinstance(key, str) and key in APPEARANCES else "astral"
        self.current = APPEARANCES[self.key]

    def __getattr__(self, name):
        return getattr(self.current, name)


skin = Theme()
