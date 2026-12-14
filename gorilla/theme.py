"""Colors, fonts, icons and the Qt stylesheet (matches the design mockups). Light and dark palettes.

Colors are module attributes (T.ACCENT, T.TEXT …) read at widget-build / paint time; apply() swaps the palette.
After apply() the main window is rebuilt, so inline styles pick up the new colors.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

LIGHT = {
    "BG": "#F6F7F5", "SURFACE": "#FFFFFF", "SIDEBAR": "#FBFBFA",
    "BORDER": "#E3E6E1", "BORDER_STRONG": "#D5DAD3", "ROW_LINE": "#EEF0EC",
    "TEXT": "#1A1F1C", "TEXT2": "#3D453F", "MUTED": "#5D665F", "FAINT": "#8A938C",
    "ACCENT": "#2F6B4F",        # fills: primary buttons, bars, selection marker
    "ACCENT_HOVER": "#1F4A36",
    "ON_ACCENT": "#FFFFFF",     # text on ACCENT fills
    "ACCENT_TEXT": "#2F6B4F",   # accent used as text color (translation, links)
    "ACCENT_DARK": "#1F4A36",   # text on ACCENT_TINT
    "ACCENT_TINT": "#E7F0EA",
    "GOOD_TEXT": "#1E6146",
    "LEARN": "#C98A1B", "LEARN_TEXT": "#7A4F0A", "LEARN_NUM": "#8A5A0C",
    "LEARN_TINT": "#FBF3E2", "LEARN_BORDER": "#E2C88F", "LEARN_HOVER": "#F7EACF",
    "IGNORE": "#A4ACA6", "HIGHLIGHT": "#F6E7C8", "SEG_BG": "#ECEFEA", "CHIP_BG": "#F1F3F0",
    "HOVER": "#F8FAF7", "BAR_EMPTY": "#DDE2DB", "DROP_BORDER": "#B9C3BB",
    "SCROLL": "#CBD1CA", "SCROLL_HOVER": "#AEB6AE", "TIP_BG": "#1A1F1C", "TIP_TEXT": "#FFFFFF",
}
DARK = {
    "BG": "#131614", "SURFACE": "#1B1F1C", "SIDEBAR": "#171A18",
    "BORDER": "#2A302C", "BORDER_STRONG": "#3A423D", "ROW_LINE": "#232825",
    "TEXT": "#E7ECE8", "TEXT2": "#C3CBC5", "MUTED": "#98A29B", "FAINT": "#6E7871",
    "ACCENT": "#2E7553",
    "ACCENT_HOVER": "#38875F",
    "ON_ACCENT": "#FFFFFF",
    "ACCENT_TEXT": "#7DCAA1",
    "ACCENT_DARK": "#A9DEC1",
    "ACCENT_TINT": "#1E3328",
    "GOOD_TEXT": "#7DCAA1",
    "LEARN": "#D9A13A", "LEARN_TEXT": "#EBC47C", "LEARN_NUM": "#E3B25E",
    "LEARN_TINT": "#33291A", "LEARN_BORDER": "#5E4A25", "LEARN_HOVER": "#3D3120",
    "IGNORE": "#6E7871", "HIGHLIGHT": "#4E4123", "SEG_BG": "#222724", "CHIP_BG": "#252A27",
    "HOVER": "#20251F", "BAR_EMPTY": "#2F3631", "DROP_BORDER": "#3F4A43",
    "SCROLL": "#3A423D", "SCROLL_HOVER": "#4D5650", "TIP_BG": "#2B322D", "TIP_TEXT": "#E7ECE8",
}
# kind -> (background, text) for chips
KIND_LIGHT = {
    "phrasal verb": ("#E6EEF9", "#1F4C8F"), "idiom": ("#F3E8F6", "#6B2F80"), "word": ("#EEF0EE", "#3D453F"),
    "slang": ("#FCEBDF", "#8F4310"), "expression": ("#E3F2EB", "#1E6146"), "collocation": ("#E6F0F3", "#24566A"),
    "reference": ("#FFF2CC", "#6E5200"),
}
KIND_DARK = {
    "phrasal verb": ("#1D2A3B", "#A3C4F0"), "idiom": ("#2D2234", "#D9AEE8"), "word": ("#262B28", "#C3CBC5"),
    "slang": ("#382618", "#F2B78F"), "expression": ("#1C3127", "#8FD4B1"), "collocation": ("#1B2D33", "#90C9DA"),
    "reference": ("#37301A", "#E9D184"),
}

DARK_MODE = False
KIND_COLORS = KIND_LIGHT
globals().update(LIGHT)

TEXT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Arial"]
HEAD_FAMILIES = ["Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", "Arial"]
ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Courier New"]

# Segoe Fluent Icons / MDL2 code points (same in both fonts)
ICON = {
    "search": "", "settings": "", "add": "", "download": "", "back": "",
    "star": "", "check": "", "folder": "", "video": "", "info": "",
    "chevron": "", "link": "", "upload": "", "left": "", "right": "",
    "undo": "", "eye": "",
}


def apply(dark: bool) -> None:
    """Switch the palette (module attributes) and rebuild QSS."""
    global DARK_MODE, KIND_COLORS, QSS
    DARK_MODE = dark
    globals().update(DARK if dark else LIGHT)
    KIND_COLORS = KIND_DARK if dark else KIND_LIGHT
    QSS = build_qss()


def font(px: int, weight: int = 400, families: list[str] | None = None) -> QFont:
    f = QFont()
    f.setFamilies(families or TEXT_FAMILIES)
    f.setPixelSize(px)
    f.setWeight(QFont.Weight(weight))
    return f


def head_font(px: int, weight: int = 700) -> QFont:
    return font(px, weight, HEAD_FAMILIES)


def icon_font(px: int = 16) -> QFont:
    return font(px, 400, ICON_FAMILIES)


def palette() -> QPalette:
    """Fusion palette for parts the stylesheet doesn't reach (message boxes, dialogs, menus)."""
    p = QPalette()
    g = globals()
    for role, key in ((QPalette.Window, "BG"), (QPalette.WindowText, "TEXT"), (QPalette.Base, "SURFACE"),
                      (QPalette.AlternateBase, "SIDEBAR"), (QPalette.Text, "TEXT"), (QPalette.Button, "SURFACE"),
                      (QPalette.ButtonText, "TEXT"), (QPalette.Highlight, "ACCENT"),
                      (QPalette.HighlightedText, "ON_ACCENT"), (QPalette.ToolTipBase, "TIP_BG"),
                      (QPalette.ToolTipText, "TIP_TEXT"), (QPalette.PlaceholderText, "FAINT"),
                      (QPalette.Link, "ACCENT_TEXT"), (QPalette.Mid, "BORDER_STRONG"), (QPalette.Light, "SURFACE"),
                      (QPalette.Dark, "BORDER_STRONG"), (QPalette.Shadow, "BORDER")):
        p.setColor(role, QColor(g[key]))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        p.setColor(QPalette.Disabled, role, QColor(g["FAINT"]))
    return p


def build_qss() -> str:
    g = {k: v for k, v in globals().items() if k.isupper() and isinstance(v, str)}
    return """
* {{ color: {TEXT}; }}
QMainWindow, #Root, QDialog, QMessageBox, QInputDialog {{ background: {BG}; }}
QToolTip {{ background-color: {TIP_BG}; color: {TIP_TEXT}; border: 1px solid {BORDER_STRONG}; padding: 5px 8px; }}

#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#FilePill {{ background: {CHIP_BG}; border-radius: 8px; padding: 6px 12px; color: {TEXT2}; }}

QPushButton {{ border-radius: 8px; padding: 0 14px; min-height: 36px; background: {SURFACE};
               border: 1px solid {BORDER_STRONG}; color: {TEXT}; }}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:focus {{ outline: none; border: 1px solid {ACCENT}; }}
QPushButton:disabled {{ color: {FAINT}; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; border: none; color: {ON_ACCENT}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {ACCENT_HOVER}; }}
QPushButton[kind="learn"] {{ background: {LEARN_TINT}; border: 1px solid {LEARN_BORDER}; color: {LEARN_TEXT};
                             font-weight: 600; }}
QPushButton[kind="learn"]:hover {{ background: {LEARN_HOVER}; }}
QPushButton[kind="outline"] {{ border: 1px solid {ACCENT}; color: {ACCENT_DARK}; font-weight: 600; }}
QPushButton[kind="ghost"] {{ background: transparent; border: none; text-align: left; padding: 0 8px; }}
QPushButton[kind="ghost"]:hover {{ background: {ACCENT_TINT}; }}
QPushButton[kind="icon"] {{ padding: 0; min-width: 36px; max-width: 36px; }}
QPushButton[kind="dashed"] {{ border: 1px dashed {IGNORE}; background: {SIDEBAR}; color: {TEXT2}; min-height: 48px;
                              border-radius: 12px; padding: 0 24px; }}

#Seg {{ background: {SEG_BG}; border-radius: 8px; }}
#Seg QPushButton {{ border: none; background: transparent; min-height: 30px; border-radius: 6px; padding: 0 12px;
                    color: {TEXT2}; }}
#Seg QPushButton:checked {{ background: {SURFACE}; color: {TEXT}; font-weight: 600; }}

QPushButton[pill="1"] {{ min-height: 26px; min-width: 40px; max-width: 40px; border-radius: 13px; padding: 0;
                         font-weight: 600; color: {MUTED}; }}
QPushButton[pill="1"]:checked {{ border: 1px solid {ACCENT}; background: {ACCENT_TINT}; color: {ACCENT_DARK}; }}

QLineEdit, QComboBox, QSpinBox {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px;
                                   min-height: 36px; padding: 0 10px; color: {TEXT};
                                   selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border: 1px solid {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; border: 1px solid {BORDER}; selection-background-color:
                               {ACCENT_TINT}; selection-color: {TEXT}; outline: none; padding: 4px; }}
#SearchBox {{ background: {SURFACE}; border: 1px solid {BORDER_STRONG}; border-radius: 8px; }}
#SearchBox QLineEdit {{ border: none; background: transparent; min-height: 34px; padding: 0 4px; }}

#Sidebar {{ background: {SIDEBAR}; border-right: 1px solid {BORDER}; }}
#Detail {{ background: {SURFACE}; border-left: 1px solid {BORDER}; }}
#Panel, #Card, #FilmCard, #StatCard, #ModelCard {{ background: {SURFACE}; border: 1px solid {BORDER}; }}
#Panel {{ border-radius: 12px; }}
#Card {{ border-radius: 20px; }}
#FilmCard, #StatCard {{ border-radius: 14px; }}
#FilmCard:hover, #ModelCard:hover {{ border: 1px solid {BORDER_STRONG}; background: {HOVER}; }}
#ModelCard {{ border-radius: 12px; }}
#ModelCard[selected="1"] {{ border: 2px solid {ACCENT}; }}
#Drop {{ background: {SURFACE}; border: 2px dashed {DROP_BORDER}; border-radius: 20px; }}
#Drop[hover="1"] {{ border: 2px dashed {ACCENT}; background: {ACCENT_TINT}; }}
#Quote {{ background: {BG}; border-radius: 10px; }}
#LibItem {{ border-radius: 8px; }}
#LibItem[active="1"] {{ background: {ACCENT_TINT}; }}
#LibItem:hover {{ background: {ACCENT_TINT}; }}
#ProviderBtn {{ border: none; background: transparent; text-align: left; min-height: 40px; }}
#ProviderBtn:checked {{ background: {ACCENT_TINT}; color: {ACCENT_DARK}; font-weight: 600; }}
#ProviderBtn:hover {{ background: {HOVER}; }}

QListView#Words {{ background: {SURFACE}; border: none; outline: none; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {SCROLL}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {SCROLL_HOVER}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QSplitter::handle {{ background: transparent; }}
QSplitter::handle:hover {{ background: {ACCENT_TINT}; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 4px; border: 1px solid {BORDER_STRONG};
                        background: {SURFACE}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border: 1px solid {ACCENT}; }}
QProgressBar#Busy {{ background: transparent; border: none; max-height: 3px; }}
QProgressBar#Busy::chunk {{ background: {ACCENT}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; color: {TEXT}; }}
QMenu::item:selected {{ background: {ACCENT_TINT}; color: {TEXT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
""".format(**g)


QSS = build_qss()
