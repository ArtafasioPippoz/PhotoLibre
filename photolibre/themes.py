"""Stili dell'applicazione: i fogli QSS di ChartLibre, la tavolozza chiara o scura.

Ripreso da ChartLibre (app/styles/themes.py e palettes.py): uno stile è un foglio
di styles/ più una QPalette; i token @...@ del foglio si risolvono con i colori.
"""
from __future__ import annotations

import platform
import re
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import QApplication
from photolibre.i18n import _
from photolibre.logger import applogger

STYLES_DIR = Path(__file__).parent / "styles"

STYLES = {
    "automatic": _("Automatic"),
    "macos_native": "macOS",
    "fluent_win11": "Fluent (Windows 11)",
    "ubuntu_native": "Ubuntu (GNOME)",
}
THEMES = {"light": _("Light"), "dark": _("Dark"), "system": _("Same as the system")}

# ruolo -> (chiaro, scuro), dalle tavolozze di ChartLibre
_COLOURS = {
    QPalette.ColorRole.Window: ("#f3f3f3", "#202020"),
    QPalette.ColorRole.WindowText: ("#1a1a1a", "#eaeaea"),
    QPalette.ColorRole.Base: ("#ffffff", "#1b1b1b"),
    QPalette.ColorRole.AlternateBase: ("#f7f7f7", "#262626"),
    QPalette.ColorRole.Text: ("#1a1a1a", "#eaeaea"),
    QPalette.ColorRole.BrightText: ("#ffffff", "#ffffff"),
    QPalette.ColorRole.Button: ("#fdfdfd", "#2b2b2b"),
    QPalette.ColorRole.ButtonText: ("#1a1a1a", "#eaeaea"),
    QPalette.ColorRole.Highlight: ("#2f6fe4", "#4c8df6"),
    QPalette.ColorRole.HighlightedText: ("#ffffff", "#ffffff"),
    QPalette.ColorRole.ToolTipBase: ("#ffffff", "#2b2b2b"),
    QPalette.ColorRole.ToolTipText: ("#1a1a1a", "#eaeaea"),
    QPalette.ColorRole.PlaceholderText: ("#8a8a8a", "#7f7f7f"),
    QPalette.ColorRole.Link: ("#2f6fe4", "#4c8df6"),
}
_TOKENS = {
    "ACCENT_RGB": ("47, 111, 228", "76, 141, 246"),
    # Le ombre sono scure sul chiaro e chiare sullo scuro, altrimenti spariscono.
    "SHADOW_RGB": ("0, 0, 0", "255, 255, 255"),
    "GLOW_RGB": ("255, 255, 255", "0, 0, 0"),
    "NEUTRAL_RGB": ("127, 127, 127", "127, 127, 127"),
    # Comandi che tolgono qualcosa: il rosso di «Scarta».
    "DANGER": ("#d70015", "#ff6961"),
    "DANGER_RGB": ("215, 0, 21", "255, 105, 97"),
    # Il segmento scelto: bianco sul chiaro, un grigio più chiaro del binario sullo scuro.
    "SEGMENT_ON": ("#ffffff", "#636366"),
    # Lo stato delle voci della barra: fatto (verde) e da guardare (ambra).
    "DONE": ("#178a58", "#4cc38a"),
    "TODO": ("#9a5b00", "#ffb340"),
    "TODO_RGB": ("232, 147, 12", "255, 179, 64"),
}
_DISABLED = ("#9a9a9a", "#6f6f6f")

# Su macOS pulsanti e caselle li disegna il sistema: le regole del foglio per questi
# si tolgono (come in ChartLibre), salvo la forma dei pulsanti colorati, che prendono le
# misure del disegno di quelli di sistema: alto 24 e largo quanto il pulsante.
_NATIVE_MAC = re.compile(
    r"^(?:QDialogButtonBox\s+)?QPushButton(?::[a-z-]+)*$|^(?:QCheckBox|QRadioButton)::indicator(?::[a-z-]+)*$")
_MAC_BUTTONS = """
QPushButton[primary="true"], QDialogButtonBox QPushButton[primary="true"] {
  border-radius: 6px;
  padding: 2px 14px;
  min-height: 18px;
  max-height: 18px;
  min-width: 60px;
  margin: 0px;
}
"""


def is_dark(app: QApplication, theme: str) -> bool:
    if theme != "system":
        return theme == "dark"
    hints = app.styleHints()
    hints.unsetColorScheme()  # segue di nuovo il sistema
    return hints.colorScheme() == Qt.ColorScheme.Dark


def _sheet_name(style: str) -> str:
    if style not in STYLES or style == "automatic":
        system = platform.system()
        style = {"Darwin": "macos_native", "Windows": "fluent_win11"}.get(system, "ubuntu_native")
    return style


def _without_native_mac_rules(qss: str) -> str:
    qss = re.sub(r"/\*.*?\*/", "", qss, flags=re.DOTALL)

    def rule(match: re.Match) -> str:
        selectors = [part.strip() for part in match[1].split(",")]
        if not all(_NATIVE_MAC.match(selector) for selector in selectors):
            return match[0]
        kept = [d.strip() for d in match[2].split(";") if d.strip().startswith("icon-size")]
        return f"{match[1].strip()} {{ {'; '.join(kept)}; }}\n" if kept else ""

    return re.sub(r"([^{}]+)\{([^{}]*)\}", rule, qss)


def stylesheet(style: str, dark: bool) -> str:
    """Il foglio dello stile, con i token risolti e le aggiunte di PhotoLibre."""
    name = _sheet_name(style)
    try:
        qss = (STYLES_DIR / f"{name}.qss").read_text(encoding="utf-8")
        extra = (STYLES_DIR / "photolibre.qss").read_text(encoding="utf-8")
        own = STYLES_DIR / f"photolibre_{name.split('_')[0]}.qss"
        if own.exists():  # ritocchi che servono a un solo stile
            extra += own.read_text(encoding="utf-8")
    except OSError as exc:
        applogger.warning(_("Unreadable stylesheet: {0}").format(exc))
        return ""
    if platform.system() == "Darwin":
        qss = _without_native_mac_rules(qss) + _MAC_BUTTONS
    qss += extra
    side = 1 if dark else 0
    for token, values in _TOKENS.items():
        qss = qss.replace(f"@{token}@", values[side])
    # palette(mid) è pensato per fondi chiari: sullo scuro il testo secondario sparisce.
    qss = qss.replace("palette(mid)", "#a1a1a6" if dark else "#6e6e73")
    qss = qss.replace("@UI_FONT_FAMILY@", f'"{QFont().defaultFamily()}"')
    # Frecce e spunta: in ChartLibre le icone si generano all'avvio, qui sono file SVG.
    theme = "dark" if dark else "light"
    icons = (STYLES_DIR / "icons").as_posix()
    return re.sub(r"url\(@ICON:(\w+)@\)", lambda m: f'url("{icons}/{m[1]}_{theme}.svg")', qss)


def palette(dark: bool) -> QPalette:
    result = QPalette()
    side = 1 if dark else 0
    for role, values in _COLOURS.items():
        result.setColor(role, QColor(values[side]))
    result.setColor(QPalette.ColorRole.Mid, QColor("#98989d" if dark else "#8e8e93"))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText,
                 QPalette.ColorRole.ButtonText):
        result.setColor(QPalette.ColorGroup.Disabled, role, QColor(_DISABLED[side]))
    return result


def apply(app: QApplication, style: str, theme: str) -> bool:
    """Applica stile e tema, subito. Ritorna True se il risultato è scuro."""
    dark = is_dark(app, theme)
    # I controlli nativi seguono il tema scelto, non quello del sistema.
    if theme != "system":
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
    app.setPalette(palette(dark))
    app.setStyleSheet(stylesheet(style, dark))
    return dark
