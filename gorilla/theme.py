"""Colors, fonts, icons and the Qt stylesheet (matches the design mockups)."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont

BG = "#F6F7F5"
SURFACE = "#FFFFFF"
SIDEBAR = "#FBFBFA"
BORDER = "#E3E6E1"
BORDER_STRONG = "#D5DAD3"
ROW_LINE = "#EEF0EC"
TEXT = "#1A1F1C"
TEXT2 = "#3D453F"
MUTED = "#5D665F"
FAINT = "#8A938C"
ACCENT = "#2F6B4F"
ACCENT_DARK = "#1F4A36"
ACCENT_TINT = "#E7F0EA"
LEARN = "#C98A1B"
LEARN_TEXT = "#7A4F0A"
LEARN_TINT = "#FBF3E2"
LEARN_BORDER = "#E2C88F"
IGNORE = "#A4ACA6"
HIGHLIGHT = "#F6E7C8"
SEG_BG = "#ECEFEA"
CHIP_BG = "#F1F3F0"
HOVER = "#F8FAF7"

# kind -> (background, text) for chips
KIND_COLORS = {
    "phrasal verb": ("#E6EEF9", "#1F4C8F"),
    "idiom": ("#F3E8F6", "#6B2F80"),
    "word": ("#EEF0EE", "#3D453F"),
    "slang": ("#FCEBDF", "#8F4310"),
    "expression": ("#E3F2EB", "#1E6146"),
    "collocation": ("#E6F0F3", "#24566A"),
    "reference": ("#FFF2CC", "#6E5200"),
}

TEXT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Arial"]
HEAD_FAMILIES = ["Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", "Arial"]
ICON_FAMILIES = ["Segoe Fluent Icons", "Segoe MDL2 Assets"]
MONO_FAMILIES = ["Cascadia Mono", "Consolas", "Courier New"]

# Segoe Fluent Icons / MDL2 code points (same in both fonts)
ICON = {
    "search": "", "settings": "", "add": "", "download": "", "back": "",
    "star": "", "check": "", "folder": "", "video": "", "info": "",
    "chevron": "", "link": "", "upload": "", "left": "", "right": "",
    "undo": "", "cards": "", "list": "", "eye": "",
}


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


def c(hex_: str) -> QColor:
    return QColor(hex_)


QSS = f"""
* {{ color: {TEXT}; }}
QMainWindow, #Root {{ background: {BG}; }}
QToolTip {{ background: {TEXT}; color: white; border: none; padding: 6px 8px; border-radius: 6px; }}

#Header {{ background: {SURFACE}; border-bottom: 1px solid {BORDER}; }}
#Logo {{ background: {ACCENT}; color: white; border-radius: 8px; }}
#FilePill {{ background: {CHIP_BG}; border-radius: 8px; padding: 6px 12px; color: {TEXT2}; }}
#Muted, QLabel[muted="1"] {{ color: {MUTED}; }}
QLabel[section="1"] {{ color: {MUTED}; font-weight: 600; letter-spacing: 1px; }}

QPushButton {{ border-radius: 8px; padding: 0 14px; min-height: 36px; background: {SURFACE};
               border: 1px solid {BORDER_STRONG}; color: {TEXT}; }}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:focus {{ outline: none; border: 1px solid {ACCENT}; }}
QPushButton:disabled {{ color: {FAINT}; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {ACCENT_DARK}; }}
QPushButton[kind="learn"] {{ background: {LEARN_TINT}; border: 1px solid {LEARN_BORDER}; color: {LEARN_TEXT};
                             font-weight: 600; }}
QPushButton[kind="learn"]:hover {{ background: #F7EACF; }}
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
                                   min-height: 36px; padding: 0 10px; selection-background-color: {ACCENT_TINT};
                                   selection-color: {TEXT}; }}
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
#Drop {{ background: {SURFACE}; border: 2px dashed #B9C3BB; border-radius: 20px; }}
#Drop[hover="1"] {{ border: 2px dashed {ACCENT}; background: {ACCENT_TINT}; }}
#Quote {{ background: {BG}; border-radius: 10px; }}
#Hint {{ background: {ACCENT_TINT}; border-radius: 10px; color: {ACCENT_DARK}; }}
#LibItem {{ border-radius: 8px; }}
#LibItem[active="1"] {{ background: {ACCENT_TINT}; }}
#LibItem:hover {{ background: {ACCENT_TINT}; }}
#ProviderBtn {{ border: none; background: transparent; text-align: left; min-height: 40px; }}
#ProviderBtn:checked {{ background: {ACCENT_TINT}; color: {ACCENT_DARK}; font-weight: 600; }}
#ProviderBtn:hover {{ background: {HOVER}; }}

QListView#Words {{ background: {SURFACE}; border: 1px solid {BORDER}; border-radius: 12px; outline: none; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #CBD1CA; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #AEB6AE; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QProgressBar#Busy {{ background: transparent; border: none; max-height: 3px; }}
QProgressBar#Busy::chunk {{ background: {ACCENT}; }}
QMenu {{ background: {SURFACE}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT_TINT}; color: {TEXT}; }}
"""
