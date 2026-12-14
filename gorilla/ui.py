"""Qt GUI (design from the mockups): start screen + library, word list with details, cards, AI settings."""
from __future__ import annotations

import csv
import html
import random
import re
import sys
import threading
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QEvent, QModelIndex, QPoint, QRect, QRectF, QSize, Qt, QThread, QTimer,
                            QUrl, Signal)
from PySide6.QtGui import (QColor, QDesktopServices, QGuiApplication, QResizeEvent, QFontMetrics, QIcon, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygonF, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView, QMainWindow, QMenu,
                               QMessageBox, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter, QBoxLayout, QCheckBox, QProgressDialog,
                               QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget, QLayout)

from . import theme as T
from .config import CEFR_LEVELS, FILM_TOKENS_IN, FILM_TOKENS_OUT, PROVIDERS, Settings
from .extractor import KIND_RU, KINDS, extract, freq_label
from .languages import LANGS, PLACEHOLDERS, UI_NAMES, detect, lang_from_tag, links
from . import __version__, updater
from .llm import LLMError, ping, preload
from .storage import STATUS_IGNORE, STATUS_KNOWN, STATUS_LEARN, STATUS_NEW, Store
from .subtitles import SUB_EXT, VIDEO_EXT, SubtitleError, list_sources, load_any

THEMES = ["system", "light", "dark"]
NATIVE_LANGS = ["Russian", "Ukrainian", "Kazakh", "Belarusian", "German", "Spanish", "Polish", "Turkish"]
NATIVE_RU = {"Russian": "Русский", "Ukrainian": "Українська", "Kazakh": "Қазақша", "Belarusian": "Беларуская",
             "German": "Deutsch", "Spanish": "Español", "Polish": "Polski", "Turkish": "Türkçe"}


# ================================================================ helpers
def plural(n: int, one: str, few: str, many: str) -> str:
    n10, n100 = n % 10, n % 100
    w = one if n10 == 1 and n100 != 11 else few if 2 <= n10 <= 4 and not 12 <= n100 <= 14 else many
    return f"{n} {w}"


def safe_cell(v) -> str:
    """CSV cell that Excel won't treat as a formula (text comes from an LLM)."""
    s = str(v or "")
    return "'" + s if s[:1] in ("=", "+", "-", "@") else s


def flat(s: str) -> str:
    """One line, no tabs — for the Anki TSV."""
    return re.sub(r"[\t\r\n]+", " ", s or "")


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


def glyph_icon(name: str, color: str | None = None, px: int = 16) -> QIcon:
    color = color or T.TEXT
    pm = QPixmap(px * 2, px * 2)
    pm.setDevicePixelRatio(2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setFont(T.icon_font(px))
    p.setPen(QColor(color))
    p.drawText(QRect(0, 0, px, px), Qt.AlignCenter, T.ICON[name])
    p.end()
    return QIcon(pm)


def app_icon() -> QIcon:
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(T.ACCENT))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(8, 8, 240, 240), 56, 56)
    f = T.font(150, 700, ["Segoe UI Emoji"])
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "🦍")
    p.end()
    return QIcon(pm)


def label(text: str = "", px: int = 13, weight: int = 400, color: str | None = None, wrap: bool = False,
          head: bool = False) -> QLabel:
    lb = QLabel(text)
    lb.setFont(T.head_font(px, weight) if head else T.font(px, weight))
    if color:
        lb.setStyleSheet(f"color: {color}; background: transparent;")
    lb.setWordWrap(wrap)
    return lb


def section(text: str) -> QLabel:
    lb = label(text.upper(), 11, 600, T.MUTED)
    return lb


def button(text: str, kind: str = "", icon: str | None = None, icon_color: str | None = None,
           height: int | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if icon:
        col = icon_color or (T.ON_ACCENT if kind == "primary" else T.TEXT2)
        b.setIcon(glyph_icon(icon, col, 14))
        b.setIconSize(QSize(14, 14))
    if height:
        b.setMinimumHeight(height)
    b.setCursor(Qt.PointingHandCursor)
    return b


def chip(text: str, bg: str, fg: str, px: int = 12, weight: int = 500) -> QLabel:
    lb = QLabel(text)
    lb.setFont(T.font(px, weight))
    lb.setStyleSheet(f"background: {bg}; color: {fg}; border-radius: 6px; padding: 3px 8px;")
    lb.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return lb


def kind_chip_colors(kind: str) -> tuple[str, str]:
    return T.KIND_COLORS.get(kind, T.KIND_COLORS["word"])


def repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def freq_bars(zipf: float | None) -> int:
    if zipf is None:
        return 0
    return 1 if zipf < 2.5 else 2 if zipf < 3.5 else 3 if zipf < 4.5 else 4 if zipf < 5.5 else 5


_ART = re.compile(r"^(?:(?:le|la|les|un|une|der|die|das|ein|eine|el|los|las|il|lo|gli|os|as|the|to)\s+|l')", re.I)


def highlight(example: str, term: str) -> str:
    """HTML of the example line with the term (or its first word's stem) highlighted."""
    ex = html.escape(example)
    base = re.sub(rf"\b({PLACEHOLDERS})\b", "", term.replace("’", "'"), flags=re.I)
    base = _ART.sub("", re.sub(r"\s+", " ", base).strip())
    words = [w for w in re.findall(r"[\w']+", base) if w]
    if not words:
        return ex
    stems = [re.escape(w[:max(3, len(w) - 2)]) for w in words]
    pats = [r"\b" + r"\w*\W+(?:\w+\W+){0,2}?".join(stems) + r"\w*", r"\b" + stems[0] + r"\w*"]
    for pat in pats:
        m = re.search(pat, ex.replace("&#x27;", "'"), flags=re.I)
        if m:
            src = ex.replace("&#x27;", "'")
            return (src[:m.start()] + f"<span style='background:{T.HIGHLIGHT}; font-style:normal; font-weight:600'>"
                    + src[m.start():m.end()] + "</span>" + src[m.end():])
    return ex


def film_stats(items: list[dict] | None, statuses: dict[str, str]) -> dict:
    if items is None:
        return {"total": 0, "known": 0, "learn": 0, "ignore": 0, "new": 0, "analyzed": False}
    st = [statuses.get(it["key"], STATUS_NEW) for it in items]
    known, learn, ign = st.count(STATUS_KNOWN), st.count(STATUS_LEARN), st.count(STATUS_IGNORE)
    return {"total": len(items), "known": known, "learn": learn, "ignore": ign,
            "new": len(items) - known - learn - ign, "analyzed": True}


def cost_hint(model: str, preset: dict) -> str:
    for m in preset["models"]:
        if m[0] == model:
            if not (m[3] or m[4]):
                return "бесплатно"
            return f"≈ ${(FILM_TOKENS_IN * m[3] + FILM_TOKENS_OUT * m[4]) / 1e6:.2f} за фильм"
    return ""


# ================================================================ small widgets
class ElidedLabel(QLabel):
    def __init__(self, text="", px=13, weight=400, color=None):
        super().__init__(text)
        self.setFont(T.font(px, weight))
        self._color = color or T.TEXT
        self.setMinimumWidth(10)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(QColor(self._color))
        p.setFont(self.font())
        p.drawText(self.rect(), Qt.AlignVCenter | Qt.AlignLeft,
                   QFontMetrics(self.font()).elidedText(self.text(), Qt.ElideRight, self.width()))


class FlowLayout(QLayout):
    """Left-to-right layout that wraps to the next line (chips in the details panel)."""

    def __init__(self, spacing: int = 6):
        super().__init__()
        self._items = []
        self._sp = spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, i):
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i):
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):
        return Qt.Orientation(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, w):
        return self._do(QRect(0, 0, w, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for it in self._items:
            size = size.expandedTo(it.minimumSize())
        return size

    def _do(self, rect, test):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            hint = it.sizeHint()
            if x + hint.width() > rect.right() + 1 and line_h > 0:
                x, y, line_h = rect.x(), y + line_h + self._sp, 0
            if not test:
                it.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._sp
            line_h = max(line_h, hint.height())
        return y + line_h - rect.y()


class ElideLabel(QLabel):
    """QLabel (keeps stylesheet look) that elides its text to the available width; full text in the tooltip."""

    def __init__(self, text: str = "", mode=Qt.ElideRight):
        super().__init__()
        self._mode = mode
        self._full = ""
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setText(text)

    def setText(self, text: str):
        self._full = text or ""
        self._elide()

    def text(self) -> str:
        return self._full

    def sizeHint(self):
        sh = super().sizeHint()
        m = self.contentsMargins()
        w = QFontMetrics(self.font()).horizontalAdvance(self._full) + m.left() + m.right() + 26
        return QSize(min(w, self.maximumWidth()), sh.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._elide()

    def _elide(self):
        m = self.contentsMargins()
        avail = max(10, self.contentsRect().width() - 4 - (24 if self.objectName() == "FilePill" else 0))
        shown = QFontMetrics(self.font()).elidedText(self._full, self._mode, avail)
        QLabel.setText(self, shown)
        self.setToolTip(self._full if shown != self._full else "")
        del m


class StackBar(QWidget):
    """Thin rounded bar made of colored segments: [(fraction, color), ...]."""

    def __init__(self, height=6):
        super().__init__()
        self.setFixedHeight(height)
        self.segments: list[tuple[float, str]] = []

    def set_segments(self, segs):
        self.segments = segs
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.setClipPath(path)
        p.fillRect(r, QColor(T.BORDER))
        x = 0.0
        for frac, col in self.segments:
            w = r.width() * max(0.0, min(1.0, frac))
            p.fillRect(QRectF(x, 0, w, r.height()), QColor(col))
            x += w


class Clickable(QFrame):
    clicked = Signal()

    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_StyledBackground, True)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(e)


class Segmented(QFrame):
    changed = Signal(int)

    def __init__(self, labels: list[str]):
        super().__init__()
        self.setObjectName("Seg")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.buttons: list[QPushButton] = []
        for i, t in enumerate(labels):
            b = QPushButton(t)
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFont(T.font(13))
            self.group.addButton(b, i)
            lay.addWidget(b)
            self.buttons.append(b)
        self.buttons[0].setChecked(True)
        self.group.idClicked.connect(self.changed.emit)

    def set_labels(self, labels):
        for b, t in zip(self.buttons, labels):
            b.setText(t)

    def index(self) -> int:
        return self.group.checkedId()

    def set_index(self, i: int):
        self.buttons[i].setChecked(True)


class Radio(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(18, 18)
        self.on = False

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.on:
            p.setPen(QPen(QColor(T.ACCENT), 6))
            p.drawEllipse(QRectF(3, 3, 12, 12))
        else:
            p.setPen(QPen(QColor(T.IGNORE), 2))
            p.drawEllipse(QRectF(1, 1, 16, 16))


def hline() -> QFrame:
    f = QFrame()
    f.setFixedHeight(1)
    f.setStyleSheet(f"background: {T.ROW_LINE}; border: none;")
    return f


def hbox(*widgets, spacing=8, margins=(0, 0, 0, 0)) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(spacing)
    lay.setContentsMargins(*margins)
    for w in widgets:
        if w == "stretch":
            lay.addStretch()
        elif isinstance(w, QWidget):
            lay.addWidget(w)
        else:
            lay.addLayout(w)
    return lay


def clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        if it.widget():
            w = it.widget()
            w.hide()  # deleteLater is deferred — without this the old widget is painted for a frame
            w.setParent(None)
            w.deleteLater()
        elif it.layout():
            clear_layout(it.layout())


# ================================================================ worker
class AnalyzeWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(list, bool, str, str, str)  # items, from_cache, lang, text_hash, params
    failed = Signal(str)
    warn = Signal(str)  # partial result: some fragments failed (not cached)

    def __init__(self, path: str, settings: Settings, store: Store, force: bool, source_id: str | None = None):
        super().__init__()
        self.path, self.settings, self.store, self.force = path, settings, store, force
        self.source_id = source_id
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.progress.emit(0, 0, "Читаю субтитры…")
            text, tag = load_any(self.path, self.source_id)
            s = self.settings
            lang = s.source_language if s.source_language in LANGS else (lang_from_tag(tag) or detect(text))
            h = self.store.text_hash(text)
            params = f"v3|{lang}|{s.provider}|{s.model}|{s.native_language}|{s.min_level}"
            if not self.force:
                cached = self.store.get_cache(h, params)
                if cached is not None:
                    self.done.emit(cached, True, lang, h, params)
                    return
            self.progress.emit(0, 0, f"{plural(len(text.splitlines()), 'строка', 'строки', 'строк')} субтитров, "
                                     f"язык: {LANGS[lang][1]}")
            items, errors = extract(text, s, lang, progress=self.progress.emit, cancelled=lambda: self._cancel)
            if self._cancel:
                self.failed.emit("Отменено.")
                return
            if not items:
                self.failed.emit("\n".join(errors) if errors else "ИИ не нашёл ни одного слова — проверь субтитры.")
                return
            if errors:  # incomplete: show it, but don't cache, so re-opening retries the whole film
                self.done.emit(items, False, lang, "", "")
                self.warn.emit("Часть фильма не разобрана, список неполный:\n" + "\n".join(errors[:3])
                               + "\n\nОткрой файл ещё раз, чтобы повторить.")
                return
            self.store.put_cache(h, params, Path(self.path).name, items)
            self.done.emit(items, False, lang, h, params)
        except (SubtitleError, LLMError) as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001 — show anything unexpected instead of crashing the UI
            self.failed.emit(f"{type(e).__name__}: {e}")


# ================================================================ header
class Header(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("Header")
        self.setAttribute(Qt.WA_StyledBackground, True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(20, 10, 20, 10)
        lay.setSpacing(14)
        self.home = Clickable("HomeLink")
        hl = QHBoxLayout(self.home)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(10)
        logo = QLabel("G")
        logo.setObjectName("Logo")
        logo.setFixedSize(32, 32)
        logo.setAlignment(Qt.AlignCenter)
        logo.setFont(T.head_font(18, 700))
        logo.setStyleSheet(f"background: {T.ACCENT}; color: {T.ON_ACCENT}; border-radius: 8px;")
        hl.addWidget(logo)
        hl.addWidget(label("Gorilla", 18, 700, head=True))
        self.home.setToolTip("На главную")
        lay.addWidget(self.home)

        self.file = ElideLabel(mode=Qt.ElideMiddle)  # long release names: keep the start and the end
        self.file.setObjectName("FilePill")
        self.file.setFont(T.font(13))
        self.file.setMaximumWidth(320)
        self.file.setMinimumWidth(90)
        self.file.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)  # full name if it fits, else shrink
        self.file.hide()
        lay.addWidget(self.file, 0)
        self.mode = Segmented(["Список", "Карточки"])
        self.mode.hide()
        lay.addWidget(self.mode)
        self.status = ElideLabel()
        self.status.setFont(T.font(12))
        self.status.setStyleSheet(f"color: {T.MUTED}; background: transparent;")
        self.status.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.status, 1)
        self.cancel = button("Отмена", icon=None)
        self.cancel.hide()
        lay.addWidget(self.cancel)
        self.export = button("Экспорт", icon="download")
        self.export.hide()
        lay.addWidget(self.export)
        self.open = button("Открыть фильм", "primary", icon="add")
        lay.addWidget(self.open)
        self.update_btn = button("Обновление", "outline", icon="download", icon_color=T.ACCENT_TEXT)
        self.update_btn.setToolTip("Вышла новая версия Gorilla")
        self.update_btn.hide()
        lay.addWidget(self.update_btn)
        self.settings = button("", "icon", icon="settings")
        self.settings.setToolTip("Настройки ИИ")
        lay.addWidget(self.settings)


# ================================================================ start page
class FilmCard(Clickable):
    remove = Signal()

    def __init__(self, film: dict, st: dict):
        super().__init__("FilmCard")
        self.setMinimumWidth(220)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(12)
        lay.addWidget(ElidedLabel(film["title"], 15, 600))
        bar = StackBar(6)
        if st["total"]:
            bar.set_segments([((st["known"] + st["ignore"]) / st["total"], T.ACCENT),
                              (st["learn"] / st["total"], T.LEARN)])
        lay.addWidget(bar)
        if not st["analyzed"]:
            left, right, rc = "ещё не разобран", "открыть →", T.ACCENT_DARK
        else:
            left = plural(st["total"], "выражение", "выражения", "выражений")
            right = "всё разобрано" if st["new"] == 0 else plural(st["new"], "новое", "новых", "новых")
            rc = T.GOOD_TEXT if st["new"] == 0 else T.TEXT
        lay.addLayout(hbox(label(left, 13, 400, T.MUTED), "stretch", label(right, 13, 600, rc)))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)

    def _menu(self, pos):
        m = QMenu(self)
        m.addAction("Убрать из библиотеки", self.remove.emit)
        m.exec(self.mapToGlobal(pos))


class StartPage(QScrollArea):
    open_file = Signal()
    open_folder = Signal()
    open_film = Signal(dict)
    remove_film = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        outer = QWidget()
        ol = QHBoxLayout(outer)
        ol.setContentsMargins(32, 40, 32, 40)
        ol.addStretch(1)
        body = QWidget()
        body.setMaximumWidth(1080)
        body.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        ol.addWidget(body, 100)
        ol.addStretch(1)
        self.setWidget(outer)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(36)

        self.drop = QFrame()
        self.drop.setObjectName("Drop")
        dl = QVBoxLayout(self.drop)
        dl.setContentsMargins(32, 48, 32, 48)
        dl.setSpacing(16)
        dl.setAlignment(Qt.AlignHCenter)
        tile = QLabel(T.ICON["upload"])
        tile.setFont(T.icon_font(28))
        tile.setFixedSize(64, 64)
        tile.setAlignment(Qt.AlignCenter)
        tile.setStyleSheet(f"background: {T.ACCENT_TINT}; color: {T.ACCENT_TEXT}; border-radius: 16px;")
        dl.addWidget(tile, 0, Qt.AlignHCenter)
        h1 = label("Перетащи фильм или субтитры", 30, 700, head=True)
        h1.setAlignment(Qt.AlignCenter)
        dl.addWidget(h1)
        sub = label(".mkv и .mp4 со встроенными субтитрами, или .srt, .vtt, .ass — на английском, французском, "
                    "немецком, испанском, итальянском или португальском. Покажу все слова и выражения, "
                    "которые стоит знать до просмотра.", 15, 400, T.MUTED, wrap=True)
        sub.setAlignment(Qt.AlignCenter)
        sub.setFixedWidth(600)
        sub.setMinimumHeight(66)
        dl.addWidget(sub, 0, Qt.AlignHCenter)
        b1 = button("Выбрать файл", "primary", height=44)
        b2 = button("Открыть папку с сезоном", icon="folder", height=44)
        b1.clicked.connect(self.open_file.emit)
        b2.clicked.connect(self.open_folder.emit)
        dl.addLayout(hbox("stretch", b1, b2, "stretch", spacing=10))
        lay.addWidget(self.drop)

        rec = QVBoxLayout()
        rec.setSpacing(14)
        rec.addLayout(hbox(label("Недавние", 20, 700, head=True), "stretch",
                           label("Повторное открытие бесплатно — результат в кэше", 13, 400, T.MUTED)))
        self.grid = QGridLayout()
        self.grid.setSpacing(14)
        rec.addLayout(self.grid)
        self.recent_box = QWidget()
        self.recent_box.setLayout(rec)
        lay.addWidget(self.recent_box)

        self.stats = QHBoxLayout()
        self.stats.setSpacing(14)
        lay.addLayout(self.stats)
        lay.addStretch()

    def set_drag_hover(self, on: bool):
        self.drop.setProperty("hover", "1" if on else "0")
        repolish(self.drop)

    def refresh(self, films: list[dict], statuses: dict[str, str]):
        clear_layout(self.grid)
        self.recent_box.setVisible(bool(films))
        cols = 4
        for i, f in enumerate(films[:12]):
            card = FilmCard(f, film_stats(f["items"], statuses))
            card.clicked.connect(lambda f=f: self.open_film.emit(f))
            card.remove.connect(lambda f=f: self.remove_film.emit(f))
            self.grid.addWidget(card, i // cols, i % cols)
        for c in range(cols):
            self.grid.setColumnStretch(c, 1)
        clear_layout(self.stats)
        vals = list(statuses.values())
        analyzed = sum(1 for f in films if f["items"] is not None)
        for num, cap, col in ((vals.count(STATUS_KNOWN), "слов и выражений знаю", T.TEXT),
                              (vals.count(STATUS_LEARN), "в списке «учу»", T.LEARN_NUM),
                              (analyzed, "фильмов и серий разобрано", T.TEXT)):
            box = QFrame()
            box.setObjectName("StatCard")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(18, 16, 18, 16)
            bl.setSpacing(2)
            bl.addWidget(label(f"{num:,}".replace(",", " "), 28, 700, col, head=True))
            bl.addWidget(label(cap, 13, 400, T.MUTED))
            self.stats.addWidget(box, 1)


# ================================================================ library sidebar
class LibItem(Clickable):
    def __init__(self, film: dict, st: dict, active: bool):
        super().__init__("LibItem")
        self.setProperty("active", "1" if active else "0")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 10, 8, 10)
        lay.setSpacing(6)
        lay.addWidget(ElidedLabel(film["title"], 13, 500))
        bar = StackBar(4)
        if st["total"]:
            bar.set_segments([((st["known"] + st["ignore"]) / st["total"], T.ACCENT),
                              (st["learn"] / st["total"], T.LEARN)])
        stat = "не разобран" if not st["analyzed"] else "готово" if st["new"] == 0 else f"{st['new']} нов."
        lay.addLayout(hbox(bar, label(stat, 11, 400, T.MUTED), spacing=8))


class Sidebar(QFrame):
    open_film = Signal(dict)

    def __init__(self):
        super().__init__()
        self.setObjectName("Sidebar")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setFixedWidth(210)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 16, 12, 12)
        lay.setSpacing(4)
        lay.addWidget(section("  Библиотека"))
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        inner = QWidget()
        self.items = QVBoxLayout(inner)
        self.items.setContentsMargins(0, 4, 0, 0)
        self.items.setSpacing(2)
        scroll.setWidget(inner)
        lay.addWidget(scroll, 1)
        tot = QFrame()
        tot.setStyleSheet(f"QFrame {{ border-top: 1px solid {T.BORDER}; }} QLabel {{ border: none; }}")
        tl = QVBoxLayout(tot)
        tl.setContentsMargins(8, 12, 8, 4)
        tl.setSpacing(6)
        self.tot_known, self.tot_learn, self.tot_ignore = (label("", 12, 700), label("", 12, 700, T.LEARN_NUM),
                                                           label("", 12, 700))
        for cap, val in (("Знаю", self.tot_known), ("Учу", self.tot_learn), ("Игнор", self.tot_ignore)):
            tl.addLayout(hbox(label(cap, 12, 400, T.MUTED), "stretch", val))
        lay.addWidget(tot)

    def refresh(self, films, statuses, active_path):
        clear_layout(self.items)
        for f in films:
            it = LibItem(f, film_stats(f["items"], statuses), f["path"] == active_path)
            it.clicked.connect(lambda f=f: self.open_film.emit(f))
            self.items.addWidget(it)
        self.items.addStretch()
        vals = list(statuses.values())
        self.tot_known.setText(str(vals.count(STATUS_KNOWN)))
        self.tot_learn.setText(str(vals.count(STATUS_LEARN)))
        self.tot_ignore.setText(str(vals.count(STATUS_IGNORE)))


# ================================================================ word list
ItemRole = Qt.UserRole + 1
StatusRole = Qt.UserRole + 2

SORT_MODES = [
    ("Сложные сверху", "diff_desc"),
    ("Простые сверху", "diff_asc"),
    ("Редкие слова сверху", "rare"),
    ("Как в фильме", "order"),
    ("Чаще в фильме", "count"),
    ("Перемешать", "shuffle"),
    ("По алфавиту", "alpha"),
]
STATUS_FILTERS = ["new", "learn", "known", "all"]
LIST_MIN_W = 500  # filter rows wrap and list columns drop below this; the details panel gets the rest
# header-click sorting: value getters (None = no value, listed last) and the first-click direction
COLUMN_KEYS = {
    "term": lambda x: x["term"].lower(),
    "kind": lambda x: KINDS.index(x["kind"]) if x["kind"] in KINDS else len(KINDS),
    "cefr": lambda x: CEFR_LEVELS.index(x["cefr"]) if x["cefr"] in CEFR_LEVELS else None,
    "freq": lambda x: x["zipf"],
    "count": lambda x: x["count"],
    "diff": lambda x: x.get("difficulty"),
}
COLUMN_DEFAULT_DESC = {"term": False, "kind": False, "cefr": True, "freq": False, "count": True, "diff": True}


class WordsModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items: list[dict] = []
        self.status: dict[str, str] = {}
        self.view: list[dict] = []
        self.flt = {"status": "new", "kind": "", "level": "", "search": ""}
        self.mode = "diff_desc"
        self.col_sort: tuple[str, bool] | None = None  # (column, descending) when mode == "column"

    def st(self, it) -> str:
        return self.status.get(it["key"], STATUS_NEW)

    def set_items(self, items, status):
        self.items = items
        self.status = status
        for it in items:
            it.setdefault("rand", random.random())
        self.rebuild()

    def _accept(self, it) -> bool:
        st, f = self.st(it), self.flt
        if f["status"] == "new" and st != STATUS_NEW:
            return False
        if f["status"] == "learn" and st != STATUS_LEARN:
            return False
        if f["status"] == "known" and st not in (STATUS_KNOWN, STATUS_IGNORE):
            return False
        if f["kind"] and it["kind"] != f["kind"]:
            return False
        if f["level"] and it["cefr"] and CEFR_LEVELS.index(it["cefr"]) < CEFR_LEVELS.index(f["level"]):
            return False
        s = f["search"]
        if s and s not in it["term"].lower() and s not in it["translation"].lower() and s not in it["example"].lower():
            return False
        return True

    def rebuild(self):
        if self.mode == "column" and self.col_sort:
            col, desc = self.col_sort
            g = COLUMN_KEYS[col]
            rows = [it for it in self.items if self._accept(it)]
            have = [it for it in rows if g(it) is not None]
            missing = [it for it in rows if g(it) is None]  # e.g. no frequency for phrases: always at the end
            self.beginResetModel()
            self.view = sorted(have, key=lambda x: (g(x), x["term"].lower()), reverse=desc) + missing
            self.endResetModel()
            return
        key = {
            "diff_desc": lambda x: -x["difficulty"],
            "diff_asc": lambda x: x["difficulty"],
            "rare": lambda x: 99 if x["zipf"] is None else x["zipf"],
            "order": lambda x: x["order"],
            "count": lambda x: -x["count"],
            "shuffle": lambda x: x["rand"],
            "alpha": lambda x: x["term"].lower(),
        }.get(self.mode, lambda x: -x["difficulty"])
        self.beginResetModel()
        self.view = sorted((it for it in self.items if self._accept(it)), key=key)
        self.endResetModel()

    def counts(self) -> dict[str, int]:
        sts = [self.st(it) for it in self.items]
        return {"new": sts.count(STATUS_NEW), "learn": sts.count(STATUS_LEARN),
                "known": sts.count(STATUS_KNOWN) + sts.count(STATUS_IGNORE), "all": len(sts)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.view)

    def data(self, idx, role=Qt.DisplayRole):
        it = self.view[idx.row()]
        if role == ItemRole:
            return it
        if role == StatusRole:
            return self.st(it)
        if role == Qt.DisplayRole:
            return it["term"]
        if role == Qt.ToolTipRole:
            return f"<b>{html.escape(it['term'])}</b> — {html.escape(it['translation'])}<br>{html.escape(it['meaning'])}"
        return None


def draw_status_icon(p: QPainter, r: QRect, st: str):
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    cx, cy = r.center().x() + 0.5, r.center().y() + 0.5
    if st == STATUS_LEARN:
        import math
        pts = []
        for k in range(10):
            rad = 8 if k % 2 == 0 else 3.6
            a = -math.pi / 2 + k * math.pi / 5
            pts.append(QPoint(round(cx + rad * math.cos(a)), round(cy + rad * math.sin(a))))
        p.setBrush(QColor(T.LEARN))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF(pts))
    elif st == STATUS_KNOWN:
        p.setBrush(QColor(T.ACCENT))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(cx - 8, cy - 8, 16, 16))
        p.setPen(QPen(QColor(T.ON_ACCENT), 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline([QPoint(round(cx - 4), round(cy)), QPoint(round(cx - 1), round(cy + 3)),
                        QPoint(round(cx + 4), round(cy - 3))])
    elif st == STATUS_IGNORE:
        p.setPen(QPen(QColor(T.IGNORE), 2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPoint(round(cx - 5), round(cy)), QPoint(round(cx + 5), round(cy)))
    else:
        p.setPen(QPen(QColor(T.FAINT), 2))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - 5, cy - 5, 10, 10))
    p.restore()


# Columns right of the term: (key, title, width). When the list is narrow they are dropped in DROP_ORDER,
# so the word + translation always keep at least TERM_MIN px.
LIST_COLS = [("kind", "ТИП", 104), ("diff", "СЛОЖН.", 54), ("cefr", "CEFR", 40), ("freq", "В ЯЗЫКЕ", 64),
             ("count", "В ФИЛЬМЕ", 66)]
COL_TITLES = {"term": "СЛОВО / ВЫРАЖЕНИЕ", **{k: t for k, t, _ in LIST_COLS}}
COL_TIPS = {"diff": "Сложность 0–10: уровень CEFR + насколько слово редкое",
            "freq": "Насколько слово распространено в языке вообще (для выражений — нет данных)",
            "count": "Сколько раз встречается в этом фильме"}
DROP_ORDER = ["freq", "diff", "count", "kind"]
COL_GAP, TERM_MIN, TERM_X = 12, 170, 46


def col_layout(left: int, right: int) -> dict[str, tuple[int, int]]:
    """{key: (x, width)} of the visible columns for a row spanning [left, right]; 'term' gets the rest."""
    x0 = left + TERM_X
    cols, drop = list(LIST_COLS), list(DROP_ORDER)
    while True:
        term_w = right - x0 - sum(w + COL_GAP for _, _, w in cols)
        if term_w >= TERM_MIN or not drop:
            break
        gone = drop.pop(0)
        cols = [c for c in cols if c[0] != gone]
    out = {"term": (x0, max(40, term_w))}
    x = right
    for key, _, w in reversed(cols):
        x -= w
        out[key] = (x, w)
        x -= COL_GAP
    return out


class WordDelegate(QStyledItemDelegate):
    H = 58

    def sizeHint(self, opt, idx):
        return QSize(200, self.H)

    def paint(self, p: QPainter, opt, idx):
        it, st = idx.data(ItemRole), idx.data(StatusRole)
        r = opt.rect
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        sel = bool(opt.state & QStyle.State_Selected)
        hover = bool(opt.state & QStyle.State_MouseOver)
        p.fillRect(r, QColor(T.ACCENT_TINT if sel else T.HOVER if hover else T.SURFACE))
        if sel:
            p.fillRect(QRect(r.left(), r.top(), 3, r.height()), QColor(T.ACCENT))
        p.setPen(QColor(T.ROW_LINE))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
        draw_status_icon(p, QRect(r.left() + 16, r.center().y() - 9, 18, 18), st)
        cols = col_layout(r.left(), r.right() - 16)
        full = QRect(0, r.top(), 0, r.height())

        x, term_w = cols["term"]
        dim = st in (STATUS_KNOWN, STATUS_IGNORE)
        f1 = T.head_font(15, 600)
        p.setFont(f1)
        p.setPen(QColor(T.FAINT if dim else T.TEXT))
        p.drawText(QRect(x, r.top() + 9, term_w, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f1).elidedText(it["term"], Qt.ElideRight, term_w))
        f2 = T.font(13)
        p.setFont(f2)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRect(x, r.top() + 30, term_w, 18), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f2).elidedText(it["translation"], Qt.ElideRight, term_w))

        if "kind" in cols:
            kx, kw = cols["kind"]
            bg, fg = kind_chip_colors(it["kind"])
            kt = KIND_RU.get(it["kind"], it["kind"])
            fk = T.font(12, 500)
            chip_r = QRectF(kx, r.center().y() - 11, min(QFontMetrics(fk).horizontalAdvance(kt) + 16, kw), 22)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(chip_r, 6, 6)
            p.setFont(fk)
            p.setPen(QColor(fg))
            p.drawText(chip_r, Qt.AlignCenter, QFontMetrics(fk).elidedText(kt, Qt.ElideRight, kw - 8))
        if "diff" in cols:
            dx, dw = cols["diff"]
            d = min(10.0, it.get("difficulty", 0) or 0)
            p.setFont(T.font(13, 600))
            p.setPen(QColor(T.LEARN_NUM if d >= 7 else T.TEXT2))
            p.drawText(full.adjusted(dx, 0, dx + dw, 0), Qt.AlignLeft | Qt.AlignVCenter, f"{d:.1f}")
        if "cefr" in cols:
            cx, cw = cols["cefr"]
            p.setFont(T.font(12, 700))
            p.setPen(QColor(T.TEXT))
            p.drawText(full.adjusted(cx, 0, cx + cw, 0), Qt.AlignLeft | Qt.AlignVCenter, it["cefr"] or "—")
        if "freq" in cols:
            fx, fw = cols["freq"]
            if it["zipf"] is None:
                p.setPen(QColor(T.FAINT))
                p.setFont(T.font(12))
                p.drawText(full.adjusted(fx, 0, fx + fw, 0), Qt.AlignLeft | Qt.AlignVCenter, "—")
            else:
                n, base = freq_bars(it["zipf"]), r.center().y() + 7
                for k in range(5):
                    h = 6 + k * 2
                    p.fillRect(QRect(fx + k * 8, base - h, 5, h), QColor(T.ACCENT if k < n else T.BAR_EMPTY))
        if "count" in cols:
            nx, nw = cols["count"]
            p.setFont(T.font(13))
            p.setPen(QColor(T.TEXT2))
            p.drawText(full.adjusted(nx, 0, nx + nw, 0), Qt.AlignLeft | Qt.AlignVCenter, f"× {it['count']}")
        p.restore()


class ListHeader(QWidget):
    """Column titles aligned with the rows; click = sort by that column, click again = reverse."""

    sort_clicked = Signal(str)

    def __init__(self, view: QListView):
        super().__init__()
        self.view = view
        self.setFixedHeight(34)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.active: tuple[str, bool] | None = None
        self._hover: str | None = None

    def columns(self) -> list[tuple[str, str, int, int]]:
        vp = self.view.viewport()
        left = vp.mapTo(self.window(), QPoint(0, 0)).x() - self.mapTo(self.window(), QPoint(0, 0)).x()
        lay = col_layout(left, left + vp.width() - 1 - 16)
        order = ["term"] + [k for k, _, _ in LIST_COLS]
        return [(k, COL_TITLES[k], *lay[k]) for k in order if k in lay]

    def _col_at(self, x: int) -> str | None:
        for key, _, cx, w in self.columns():
            if cx - 6 <= x <= cx + w:
                return key
        return None

    def paintEvent(self, e):
        p = QPainter(self)
        r = self.rect()
        f = T.font(11, 600)
        p.setFont(f)
        fm = QFontMetrics(f)
        for key, title, x, w in self.columns():
            on = self.active is not None and self.active[0] == key
            if on:
                title += " ↓" if self.active[1] else " ↑"
            p.setPen(QColor(T.TEXT if on or key == self._hover else T.MUTED))
            p.drawText(QRect(x, 0, w + 10, r.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       fm.elidedText(title, Qt.ElideRight, w + 10))

    def mouseMoveEvent(self, e):
        col = self._col_at(round(e.position().x()))
        if col != self._hover:
            self._hover = col
            self.update()

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def mouseReleaseEvent(self, e):
        col = self._col_at(round(e.position().x()))
        if col and e.button() == Qt.LeftButton:
            self.sort_clicked.emit(col)


# ================================================================ detail panel
class DetailPanel(QFrame):
    mark = Signal(str)

    def __init__(self, native_getter):
        super().__init__()
        self.native_getter = native_getter
        self.setObjectName("Detail")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumWidth(280)
        self.setMaximumWidth(900)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(22, 22, 22, 22)
        lay.setSpacing(16)

        self.chips = FlowLayout(6)
        lay.addLayout(self.chips)
        self.term = label("", 30, 700, wrap=True, head=True)
        self.term.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.term)
        self.tr = label("", 20, 600, T.ACCENT_TEXT, wrap=True)
        self.tr.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.tr)
        self.meaning = label("", 14, 400, T.TEXT2, wrap=True)
        lay.addWidget(self.meaning)
        self.quote = QFrame()
        self.quote.setObjectName("Quote")
        ql = QVBoxLayout(self.quote)
        ql.setContentsMargins(16, 14, 16, 14)
        self.example = label("", 15, 400, wrap=True)
        self.example.setTextFormat(Qt.RichText)
        self.example.setStyleSheet("font-style: italic; background: transparent;")
        ql.addWidget(self.example)
        lay.addWidget(self.quote)
        self.note = label("", 13, 400, T.MUTED, wrap=True)
        lay.addWidget(self.note)

        grid = QGridLayout()
        grid.setSpacing(8)
        self.b_known = button("Знаю · 1", "primary", height=44)
        self.b_learn = button("Учу · 2", "learn", height=44)
        self.b_ign = button("Игнор · 3", height=44)
        for i, (b, st) in enumerate(((self.b_known, STATUS_KNOWN), (self.b_learn, STATUS_LEARN),
                                     (self.b_ign, STATUS_IGNORE))):
            b.clicked.connect(lambda _=False, st=st: self.mark.emit(st))
            grid.addWidget(b, 0, i)
        lay.addLayout(grid)
        self.state = label("", 12, 400, T.MUTED)
        lay.addWidget(self.state)

        lay.addWidget(hline())
        lay.addWidget(section("Словари"))
        self.links = QVBoxLayout()
        self.links.setSpacing(0)
        lay.addLayout(self.links)
        lay.addStretch()
        self.empty = label("Выбери слово в списке", 14, 400, T.MUTED)
        lay.insertWidget(0, self.empty)
        self.show_item(None, STATUS_NEW)

    def show_item(self, it: dict | None, st: str):
        widgets = [self.term, self.tr, self.meaning, self.quote, self.note, self.b_known, self.b_learn, self.b_ign,
                   self.state]
        for w in widgets:
            w.setVisible(it is not None)
        self.empty.setVisible(it is None)
        clear_layout(self.chips)
        clear_layout(self.links)
        if it is None:
            return
        bg, fg = kind_chip_colors(it["kind"])
        self.chips.addWidget(chip(KIND_RU.get(it["kind"], it["kind"]), bg, fg))
        if it["cefr"]:
            self.chips.addWidget(chip(it["cefr"], T.CHIP_BG, T.TEXT, weight=700))
        self.chips.addWidget(chip(f"× {it['count']} в фильме", T.CHIP_BG, T.TEXT2, weight=400))
        if it.get("zipf") is not None:
            self.chips.addWidget(chip("в языке: " + freq_label(it["zipf"]), T.CHIP_BG, T.TEXT2, weight=400))
        self.chips.addWidget(chip(f"сложность {min(10.0, it.get('difficulty', 0) or 0):.1f}", T.CHIP_BG, T.TEXT2,
                                  weight=400))
        self.term.setText(it["term"])
        self.tr.setText(it["translation"])
        self.meaning.setText(it["meaning"])
        self.example.setText("«" + highlight(it["example"], it["term"]) + "»")
        self.quote.setVisible(bool(it["example"]))
        self.note.setText("ⓘ  " + it["note"] if it.get("note") else "")
        self.note.setVisible(bool(it.get("note")))
        self.state.setText({STATUS_KNOWN: "Сейчас: знаю · 0 — сбросить", STATUS_LEARN: "Сейчас: учу · 0 — сбросить",
                            STATUS_IGNORE: "Сейчас: игнор · 0 — сбросить"}.get(st, ""))
        self.state.setVisible(st != STATUS_NEW)
        for i, (name, url) in enumerate(links(it["term"], it.get("lang", "en"), self.native_getter())):
            b = button("", "ghost")
            b.setMinimumHeight(36)
            bl = QHBoxLayout(b)
            bl.setContentsMargins(4, 0, 4, 0)
            n = label(name, 14)
            h = label("Enter" if i == 0 else "↗", 12, 400, T.MUTED)
            for w in (n, h):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
            bl.addWidget(n)
            bl.addStretch()
            bl.addWidget(h)
            b.clicked.connect(lambda _=False, u=url: open_url(u))
            self.links.addWidget(b)


class ListPage(QWidget):
    selection_changed = Signal()

    def __init__(self, model: WordsModel, native_getter):
        super().__init__()
        self.model = model
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        center = QWidget()
        center.setMinimumWidth(LIST_MIN_W)
        cl = QVBoxLayout(center)
        cl.setContentsMargins(20, 16, 20, 12)
        cl.setSpacing(12)
        self.detail = DetailPanel(native_getter)
        # draggable divider between the list and the details panel
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(6)
        self.split.addWidget(center)
        self.split.addWidget(self.detail)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.handle(1).setCursor(Qt.SplitHCursor)
        self.split.handle(1).setToolTip("Потяни, чтобы изменить ширину панели")
        lay.addWidget(self.split)

        sb = QFrame()
        sb.setObjectName("SearchBox")
        sl = QHBoxLayout(sb)
        sl.setContentsMargins(10, 0, 4, 0)
        sl.setSpacing(4)
        ic = QLabel(T.ICON["search"])
        ic.setFont(T.icon_font(14))
        ic.setStyleSheet(f"color: {T.MUTED}; background: transparent;")
        sl.addWidget(ic)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск по слову, переводу, строке")
        self.search.setClearButtonEnabled(True)
        sl.addWidget(self.search)
        self.status = Segmented(["Новые", "Учу", "Знаю", "Все"])
        self.kind = QComboBox()
        self.kind.addItem("Все типы", "")
        for k in KINDS:
            self.kind.addItem(KIND_RU[k], k)
        self.sort = QComboBox()
        for t, k in SORT_MODES:
            self.sort.addItem(t, k)
        self.kind.setFixedWidth(130)
        self.sort.setFixedWidth(170)
        sb.setMinimumWidth(160)
        self.status.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        top = hbox(sb, self.kind, self.sort, spacing=10)
        top.setStretch(0, 1)
        cl.addLayout(top)

        # status switch + level pills: one row, or two rows when the list is narrow (see resizeEvent)
        self.lv_row = QBoxLayout(QBoxLayout.LeftToRight)
        self.lv_row.setSpacing(8)
        self.lv_row.addWidget(self.status, 0, Qt.AlignLeft)
        self.lv_row.addStretch()
        levels = QWidget()
        lv = QHBoxLayout(levels)
        lv.setContentsMargins(0, 0, 0, 0)
        lv.setSpacing(6)
        lv.addWidget(label("Уровень", 12, 400, T.MUTED))
        self.level_btns: list[QPushButton] = []
        for lvl in CEFR_LEVELS:
            b = QPushButton(lvl)
            b.setProperty("pill", "1")
            b.setCheckable(True)
            b.setChecked(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setFont(T.font(12, 600))
            b.setToolTip(f"Показывать слова от {lvl} и выше (клик ещё раз — все уровни)")
            b.clicked.connect(lambda _=False, lvl=lvl: self.set_level(lvl))
            lv.addWidget(b)
            self.level_btns.append(b)
        self.levels = levels
        self.lv_row.addWidget(levels, 0, Qt.AlignLeft)
        cl.addLayout(self.lv_row)
        self.summary = ElideLabel()
        self.summary.setFont(T.font(12))
        self.summary.setStyleSheet(f"color: {T.MUTED}; background: transparent;")

        panel = QFrame()
        panel.setObjectName("Panel")
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(1, 1, 1, 1)
        pl.setSpacing(0)
        self.view = QListView()
        self.head = head = ListHeader(self.view)
        head.setAttribute(Qt.WA_StyledBackground, True)
        head.setStyleSheet(f"background: {T.SIDEBAR};")
        pl.addWidget(head)
        pl.addWidget(hline())
        self.view.setObjectName("Words")
        self.view.setStyleSheet("QListView#Words { border: none; border-radius: 0; }")
        self.view.setModel(model)
        self.view.setItemDelegate(WordDelegate())
        self.view.setUniformItemSizes(True)
        self.view.setMouseTracking(True)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        pl.addWidget(self.view)
        cl.addWidget(panel, 1)
        self.empty = label("", 14, 400, T.MUTED)
        self.empty.setAlignment(Qt.AlignCenter)
        keys = label("1 знаю · 2 учу · 3 игнор · 0 сброс · Enter — словарь", 12, 400, T.MUTED)
        keys.setToolTip("↑↓ — навигация, Shift/Ctrl — выделить несколько, правый клик — меню и словари")
        foot = QHBoxLayout()
        foot.addWidget(self.summary, 1)
        foot.addWidget(keys)
        cl.addLayout(foot)
        self.min_level = ""
        self.view.selectionModel().currentChanged.connect(lambda *_: self.selection_changed.emit())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        center = self.split.widget(0).width() - 40
        need = self.status.sizeHint().width() + self.levels.sizeHint().width() + 24
        want = QBoxLayout.TopToBottom if center < need else QBoxLayout.LeftToRight
        if self.lv_row.direction() != want:
            self.lv_row.setDirection(want)
        self.head.update()

    def set_level(self, lvl: str):
        # pills = "from level X": clicking the lowest active pill again shows all levels
        self.min_level = "" if lvl == self.min_level else lvl
        start = CEFR_LEVELS.index(self.min_level) if self.min_level else 0
        for i, b in enumerate(self.level_btns):
            b.setChecked(i >= start)
        self.model.flt["level"] = self.min_level
        self.model.rebuild()
        self.selection_changed.emit()

    def current_items(self) -> list[dict]:
        rows = sorted({i.row() for i in self.view.selectionModel().selectedIndexes()})
        if not rows and self.view.currentIndex().isValid():
            rows = [self.view.currentIndex().row()]
        return [self.model.view[r] for r in rows if r < len(self.model.view)]


# ================================================================ cards
class CardsPage(QWidget):
    mark = Signal(dict, str)

    def __init__(self, native_getter, status_getter):
        super().__init__()
        self.native_getter = native_getter
        self.status_getter = status_getter
        self.history: list[tuple[dict, str, str]] = []
        self.deck: list[dict] = []
        self.i = 0
        self.session = {STATUS_KNOWN: 0, STATUS_LEARN: 0, STATUS_IGNORE: 0}
        outer = QHBoxLayout(self)
        outer.setContentsMargins(40, 32, 40, 32)
        outer.setSpacing(32)
        outer.addStretch(1)
        col = QVBoxLayout()
        col.setSpacing(20)
        colw = QWidget()
        colw.setLayout(col)
        colw.setMaximumWidth(700)
        colw.setMinimumWidth(480)
        outer.addWidget(colw, 6)

        self.prog_left = label("", 13, 400, T.MUTED)
        self.prog_right = label("", 13, 400, T.MUTED)
        self.prog_right.setTextFormat(Qt.RichText)
        col.addLayout(hbox(self.prog_left, "stretch", self.prog_right))
        self.bar = StackBar(6)
        col.addWidget(self.bar)

        self.card = QFrame()
        self.card.setObjectName("Card")
        cl = QVBoxLayout(self.card)
        cl.setContentsMargins(48, 40, 48, 40)
        cl.setSpacing(18)
        self.chips = QHBoxLayout()
        self.chips.setSpacing(6)
        cl.addLayout(self.chips)
        self.term = label("", 48, 700, wrap=True, head=True)
        self.term.setAlignment(Qt.AlignCenter)
        cl.addWidget(self.term)
        self.example = label("", 19, 400, T.TEXT2, wrap=True)
        self.example.setTextFormat(Qt.RichText)
        self.example.setAlignment(Qt.AlignCenter)
        self.example.setStyleSheet(f"font-style: italic; color: {T.TEXT2}; background: transparent;")
        cl.addWidget(self.example)
        cl.addWidget(hline())
        self.answer_stack = QStackedWidget()
        self.reveal_btn = button("Показать перевод · Пробел", "dashed")
        self.reveal_btn.clicked.connect(self.reveal)
        rb = QWidget()
        rbl = QHBoxLayout(rb)
        rbl.setContentsMargins(0, 0, 0, 0)
        rbl.addStretch()
        rbl.addWidget(self.reveal_btn)
        rbl.addStretch()
        self.answer_stack.addWidget(rb)
        ans = QWidget()
        al = QVBoxLayout(ans)
        al.setContentsMargins(0, 0, 0, 0)
        al.setSpacing(8)
        self.tr = label("", 26, 700, T.ACCENT_TEXT, wrap=True)
        self.meaning = label("", 15, 400, T.TEXT2, wrap=True)
        self.note = label("", 13, 400, T.MUTED, wrap=True)
        for w in (self.tr, self.meaning, self.note):
            w.setAlignment(Qt.AlignCenter)
            al.addWidget(w)
        self.answer_stack.addWidget(ans)
        cl.addWidget(self.answer_stack)
        col.addWidget(self.card)

        g = QGridLayout()
        g.setSpacing(12)
        self.b_learn = button("Не знаю, учу", "learn", icon="left", icon_color=T.LEARN_TEXT, height=56)
        self.b_ign = button("Игнор · 3", height=56)
        self.b_known = button("Знаю", "primary", icon="right", height=56)
        self.b_known.setLayoutDirection(Qt.RightToLeft)
        for i, (b, st) in enumerate(((self.b_learn, STATUS_LEARN), (self.b_ign, STATUS_IGNORE),
                                     (self.b_known, STATUS_KNOWN))):
            b.setFont(T.font(16, 600))
            b.clicked.connect(lambda _=False, st=st: self.do_mark(st))
            g.addWidget(b, 0, i)
        col.addLayout(g)
        self.link_row = QHBoxLayout()
        self.link_row.setSpacing(20)
        col.addLayout(self.link_row)
        col.addStretch()

        side = QVBoxLayout()
        side.setSpacing(8)
        sidew = QWidget()
        sidew.setLayout(side)
        sidew.setFixedWidth(260)
        side.addWidget(section("Дальше"))
        self.next_box = QVBoxLayout()
        self.next_box.setSpacing(8)
        side.addLayout(self.next_box)
        hint = label("Всё, что отметишь «знаю», больше не появится ни в этом фильме, ни в следующих.",
                     13, 400, T.ACCENT_DARK, wrap=True)
        hint.setObjectName("Hint")
        hint.setStyleSheet(f"background: {T.ACCENT_TINT}; color: {T.ACCENT_DARK}; border-radius: 10px; "
                           "padding: 14px;")
        side.addSpacing(12)
        side.addWidget(hint)
        side.addStretch()
        outer.addWidget(sidew, 0, Qt.AlignTop)
        outer.addStretch(1)

        for keys, fn in ((("Space",), self.reveal), (("Right", "1"), lambda: self.do_mark(STATUS_KNOWN)),
                         (("Left", "2"), lambda: self.do_mark(STATUS_LEARN)),
                         (("3",), lambda: self.do_mark(STATUS_IGNORE)), (("Backspace",), self.back)):
            for k in keys:
                sc = QShortcut(QKeySequence(k), self)
                sc.setContext(Qt.WidgetWithChildrenShortcut)
                sc.activated.connect(fn)

    def set_deck(self, items: list[dict]):
        self.deck = items
        self.i = 0
        self.history = []
        self.session = {STATUS_KNOWN: 0, STATUS_LEARN: 0, STATUS_IGNORE: 0}
        self.show_card()

    def current(self):
        return self.deck[self.i] if 0 <= self.i < len(self.deck) else None

    def remaining_minutes(self) -> int:
        return max(1, round((len(self.deck) - self.i) * 5 / 60)) if self.deck else 0

    def show_card(self):
        n = len(self.deck)
        s = self.session
        self.prog_left.setText(f"{min(self.i + (1 if self.current() else 0), n)} из {n}")
        self.prog_right.setText(
            f"<span style='color:{T.GOOD_TEXT};font-weight:600'>{s[STATUS_KNOWN]} знаю</span> · "
            f"<span style='color:{T.LEARN_NUM};font-weight:600'>{s[STATUS_LEARN]} учу</span> · {s[STATUS_IGNORE]} игнор")
        if n:
            self.bar.set_segments([(s[STATUS_KNOWN] / n, T.ACCENT), (s[STATUS_LEARN] / n, T.LEARN),
                                   (s[STATUS_IGNORE] / n, T.IGNORE)])
        else:
            self.bar.set_segments([])
        clear_layout(self.chips)
        clear_layout(self.link_row)
        clear_layout(self.next_box)
        it = self.current()
        for b in (self.b_learn, self.b_ign, self.b_known):
            b.setEnabled(it is not None)
        if not it:
            self.term.setText("Карточки закончились" if n else "Нет карточек")
            self.example.setText("Можно смотреть фильм." if n else
                                 "Открой фильм или поменяй фильтры во вкладке «Список».")
            self.answer_stack.hide()
            return
        self.answer_stack.show()
        self.answer_stack.setCurrentIndex(0)
        self.chips.addStretch()
        bg, fg = kind_chip_colors(it["kind"])
        self.chips.addWidget(chip(KIND_RU.get(it["kind"], it["kind"]), bg, fg))
        if it["cefr"]:
            self.chips.addWidget(chip(it["cefr"], T.CHIP_BG, T.TEXT, weight=700))
        self.chips.addWidget(chip(f"× {it['count']} в фильме", T.CHIP_BG, T.TEXT2, weight=400))
        self.chips.addStretch()
        self.term.setText(it["term"])
        self.example.setText("«" + highlight(it["example"], it["term"]) + "»" if it["example"] else "")
        self.tr.setText(it["translation"])
        self.meaning.setText(it["meaning"])
        self.note.setText(it.get("note", ""))
        self.note.setVisible(bool(it.get("note")))
        self.link_row.addStretch()
        for name, url in links(it["term"], it.get("lang", "en"), self.native_getter())[:3]:
            b = QPushButton(name)
            b.setFlat(True)
            b.setCursor(Qt.PointingHandCursor)
            b.setStyleSheet(f"QPushButton {{ border: none; background: transparent; color: {T.ACCENT_TEXT}; "
                            "min-height: 20px; padding: 0; text-decoration: underline; }}")
            b.clicked.connect(lambda _=False, u=url: open_url(u))
            self.link_row.addWidget(b)
        self.link_row.addWidget(label("Backspace — назад", 13, 400, T.MUTED))
        self.link_row.addStretch()
        for nxt in self.deck[self.i + 1:self.i + 6]:
            box = QFrame()
            box.setObjectName("FilmCard")
            bl = QHBoxLayout(box)
            bl.setContentsMargins(14, 10, 14, 10)
            t = ElidedLabel(nxt["term"], 14, 600, T.TEXT2)
            t.setFont(T.head_font(14, 600))
            bl.addWidget(t, 1)
            bl.addWidget(label(nxt["cefr"], 12, 700, T.MUTED))
            self.next_box.addWidget(box)

    def reveal(self):
        if self.current():
            self.answer_stack.setCurrentIndex(1)

    def do_mark(self, st: str):
        it = self.current()
        if not it:
            return
        self.history.append((it, self.status_getter(it), st))
        self.mark.emit(it, st)
        self.session[st] += 1
        self.i += 1
        self.show_card()

    def back(self):
        """Step back and undo the last mark (restores the previous status)."""
        if self.i == 0:
            return
        self.i -= 1
        if self.history:
            it, prev, st = self.history.pop()
            self.mark.emit(it, prev)
            self.session[st] = max(0, self.session[st] - 1)
        self.show_card()


# ================================================================ settings
class ModelCard(Clickable):
    def __init__(self, m: tuple):
        super().__init__("ModelCard")
        self.mid = m[0]
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(14)
        self.radio = Radio()
        lay.addWidget(self.radio)
        mid = QVBoxLayout()
        mid.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        idl = label(m[0], 14, 600)
        idl.setFont(T.font(14, 600, T.MONO_FAMILIES))
        top.addWidget(idl)
        if m[1]:
            top.addWidget(chip(m[1], T.LEARN_TINT, T.LEARN_TEXT, 12, 600))
        top.addStretch()
        mid.addLayout(top)
        mid.addWidget(label(m[2] or "—", 13, 400, T.MUTED, wrap=True))
        lay.addLayout(mid, 1)
        right = QVBoxLayout()
        right.setSpacing(2)
        if m[3] or m[4]:
            price = f"${m[3]:.2f} / ${m[4]:.2f}"
            film = f"фильм ≈ ${(FILM_TOKENS_IN * m[3] + FILM_TOKENS_OUT * m[4]) / 1e6:.2f}"
        else:
            price, film = "бесплатно", "на своём ПК"
        for t, col, px in ((price, T.TEXT, 13), (film, T.MUTED, 12)):
            lb = label(t, px, 400, col)
            lb.setAlignment(Qt.AlignRight)
            right.addWidget(lb)
        lay.addLayout(right)

    def set_selected(self, on: bool):
        self.radio.on = on
        self.radio.update()
        self.setProperty("selected", "1" if on else "0")
        repolish(self)


class SettingsPage(QWidget):
    back = Signal()
    changed = Signal()
    theme_changed = Signal()
    check_updates_now = Signal()

    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("Header")
        bar.setAttribute(Qt.WA_StyledBackground, True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(20, 10, 20, 10)
        bl.setSpacing(14)
        back = button("", "icon", icon="back")
        back.setToolTip("Назад (Esc)")
        back.clicked.connect(self.back.emit)
        bl.addWidget(back)
        bl.addWidget(label("Настройки ИИ", 18, 700, head=True))
        bl.addStretch()
        root.addWidget(bar)
        sc = QShortcut(QKeySequence("Esc"), self)
        sc.activated.connect(self.back.emit)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root.addWidget(scroll, 1)
        page = QWidget()
        scroll.setWidget(page)
        pl = QHBoxLayout(page)
        pl.setContentsMargins(32, 28, 32, 28)
        pl.addStretch(1)
        body = QHBoxLayout()
        body.setSpacing(24)
        bw = QWidget()
        bw.setLayout(body)
        bw.setMaximumWidth(1180)
        pl.addWidget(bw, 100)
        pl.addStretch(1)

        # providers
        nav = QVBoxLayout()
        nav.setSpacing(4)
        navw = QWidget()
        navw.setLayout(nav)
        navw.setFixedWidth(240)
        nav.addWidget(section("  Провайдер"))
        self.prov_group = QButtonGroup(self)
        self.prov_btns: dict[str, QPushButton] = {}
        for name in PROVIDERS:
            b = QPushButton()
            b.setObjectName("ProviderBtn")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            bl2 = QHBoxLayout(b)
            bl2.setContentsMargins(12, 0, 12, 0)
            nl = label(name, 14)
            dot = QLabel()
            dot.setFixedSize(8, 8)
            for w in (nl, dot):
                w.setAttribute(Qt.WA_TransparentForMouseEvents)
            bl2.addWidget(nl)
            bl2.addStretch()
            bl2.addWidget(dot)
            b.dot = dot
            b.clicked.connect(lambda _=False, n=name: self.pick_provider(n))
            self.prov_group.addButton(b)
            nav.addWidget(b)
            self.prov_btns[name] = b
        nav.addWidget(label("Зелёная точка — ключ задан. Ключи хранятся только на этом компьютере.",
                            12, 400, T.MUTED, wrap=True))
        nav.addStretch()
        body.addWidget(navw, 0, Qt.AlignTop)

        # provider details + models
        center = QVBoxLayout()
        center.setSpacing(22)
        cw = QWidget()
        cw.setLayout(center)
        cw.setMinimumWidth(480)
        body.addWidget(cw, 1, Qt.AlignTop)
        card = QFrame()
        card.setObjectName("Panel")
        card.setStyleSheet("QFrame#Panel { border-radius: 14px; }")
        kl = QVBoxLayout(card)
        kl.setContentsMargins(22, 22, 22, 22)
        kl.setSpacing(14)
        self.prov_title = label("", 22, 700, head=True)
        kl.addWidget(self.prov_title)
        kl.addWidget(label("API-ключ", 13, 500, T.TEXT2))
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        self.key.setPlaceholderText("вставь ключ сюда")
        self.key.editingFinished.connect(self.save_key)
        self.show_key = button("", "icon", icon="eye")
        self.show_key.setToolTip("Показать / скрыть")
        self.show_key.clicked.connect(lambda: self.key.setEchoMode(
            QLineEdit.Normal if self.key.echoMode() == QLineEdit.Password else QLineEdit.Password))
        self.test_btn = button("Проверить", "outline")
        self.test_btn.clicked.connect(self.test)
        kl.addLayout(hbox(self.key, self.show_key, self.test_btn, spacing=8))
        self.site = label("", 13, 400, T.MUTED)
        self.site.setOpenExternalLinks(True)
        self.site.setTextFormat(Qt.RichText)
        kl.addWidget(self.site)
        self.base_row = QWidget()
        brl = QVBoxLayout(self.base_row)
        brl.setContentsMargins(0, 0, 0, 0)
        brl.addWidget(label("Base URL", 13, 500, T.TEXT2))
        self.base = QLineEdit()
        self.base.editingFinished.connect(self.save_base)
        brl.addWidget(self.base)
        kl.addWidget(self.base_row)
        center.addWidget(card)

        center.addLayout(hbox(label("Модель", 17, 700, head=True), "stretch",
                              label("цена за 1M токенов вход / выход · фильм ≈ 20K вход + 45K выход",
                                    12, 400, T.MUTED)))
        self.models_box = QVBoxLayout()
        self.models_box.setSpacing(10)
        center.addLayout(self.models_box)
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("Другая модель — впиши ID и нажми Enter")
        self.custom.editingFinished.connect(self.save_custom)
        center.addWidget(self.custom)

        # general
        side = QVBoxLayout()
        side.setSpacing(14)
        sw = QWidget()
        sw.setLayout(side)
        sw.setFixedWidth(300)
        body.addWidget(sw, 0, Qt.AlignTop)
        gen = QFrame()
        gen.setObjectName("Panel")
        gl = QVBoxLayout(gen)
        gl.setContentsMargins(18, 18, 18, 18)
        gl.setSpacing(8)
        gl.addWidget(label("Переводить на", 13, 500, T.TEXT2))
        self.native = QComboBox()
        self.native.setEditable(True)
        for n in NATIVE_LANGS:
            self.native.addItem(NATIVE_RU.get(n, n), n)
        idx = self.native.findData(settings.native_language)
        if idx >= 0:
            self.native.setCurrentIndex(idx)
        else:
            self.native.setCurrentText(settings.native_language)
        self.native.currentIndexChanged.connect(self.save_general)
        self.native.lineEdit().editingFinished.connect(self.save_general)
        gl.addWidget(self.native)
        gl.addSpacing(6)
        gl.addWidget(label("Язык фильма", 13, 500, T.TEXT2))
        self.source = QComboBox()
        for code, name in UI_NAMES.items():
            self.source.addItem(name, code)
        self.source.setCurrentIndex(max(0, self.source.findData(settings.source_language)))
        self.source.currentIndexChanged.connect(self.save_general)
        gl.addWidget(self.source)
        gl.addSpacing(6)
        gl.addWidget(label("Одиночные слова от уровня", 13, 500, T.TEXT2))
        seg = QHBoxLayout()
        seg.setSpacing(4)
        self.lvl_group = QButtonGroup(self)
        for lv in CEFR_LEVELS[1:]:
            b = QPushButton(lv)
            b.setCheckable(True)
            b.setProperty("pill", "1")
            b.setStyleSheet("border-radius: 8px; min-height: 32px; min-width: 0; max-width: 1000px;")
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(lv == settings.min_level)
            self.lvl_group.addButton(b)
            b.clicked.connect(lambda _=False, lv=lv: self.save_level(lv))
            seg.addWidget(b)
        gl.addLayout(seg)
        gl.addWidget(label("Идиомы, фразовые глаголы и сленг — всегда", 12, 400, T.MUTED, wrap=True))
        gl.addSpacing(6)
        gl.addWidget(label("Тема", 13, 500, T.TEXT2))
        self.theme = Segmented(["Системная", "Светлая", "Тёмная"])
        self.theme.set_index(THEMES.index(settings.theme) if settings.theme in THEMES else 0)
        self.theme.changed.connect(self.save_theme)
        gl.addWidget(self.theme)
        side.addWidget(gen)

        upd = QFrame()
        upd.setObjectName("Panel")
        ul = QVBoxLayout(upd)
        ul.setContentsMargins(18, 16, 18, 16)
        ul.setSpacing(10)
        ul.addWidget(label(f"Gorilla {__version__}", 13, 600))
        self.auto_upd = QCheckBox("Проверять обновления при запуске")
        self.auto_upd.setChecked(settings.check_updates)
        self.auto_upd.toggled.connect(self.save_updates)
        ul.addWidget(self.auto_upd)
        self.check_now = button("Проверить сейчас", icon="download")
        self.check_now.clicked.connect(self.check_updates_now.emit)
        ul.addWidget(self.check_now)
        side.addWidget(upd)

        adv = QFrame()
        adv.setObjectName("Panel")
        al = QVBoxLayout(adv)
        al.setContentsMargins(18, 14, 18, 14)
        al.setSpacing(8)
        tog = button("Дополнительно  ▾", "ghost")
        tog.setFont(T.font(13, 600))
        al.addWidget(tog)
        self.adv_body = QWidget()
        abl = QVBoxLayout(self.adv_body)
        abl.setContentsMargins(0, 4, 0, 0)
        abl.setSpacing(6)
        abl.addWidget(label("Размер фрагмента, символов", 12, 400, T.TEXT2))
        self.chunk = QSpinBox()
        self.chunk.setRange(1500, 60000)
        self.chunk.setSingleStep(1000)
        self.chunk.setValue(settings.chunk_chars)
        self.chunk.valueChanged.connect(self.save_general)
        abl.addWidget(self.chunk)
        abl.addWidget(label("Параллельных запросов", 12, 400, T.TEXT2))
        self.par = QSpinBox()
        self.par.setRange(1, 16)
        self.par.setValue(settings.parallel)
        self.par.valueChanged.connect(self.save_general)
        abl.addWidget(self.par)
        self.adv_body.hide()
        tog.clicked.connect(lambda: self.adv_body.setVisible(not self.adv_body.isVisible()))
        al.addWidget(self.adv_body)
        side.addWidget(adv)
        side.addStretch()

        self.model_cards: list[ModelCard] = []
        self.pick_provider(settings.provider, save=False)

    # ---- provider / model
    def pick_provider(self, name: str, save: bool = True):
        self.s.provider = name
        self.prov_btns[name].setChecked(True)
        p = PROVIDERS[name]
        self.prov_title.setText(name)
        self.key.setText(self.s.api_keys.get(name, ""))
        self.key.setEchoMode(QLineEdit.Password)
        self.site.setText(f"Ключ можно получить: <a href='{p['site']}' style='color:{T.ACCENT_TEXT}'>{p['site']}</a>"
                          if p.get("site") else "")
        self.base.setText(self.s.base_urls.get(name) or p["base_url"])
        self.base_row.setVisible(p["kind"] != "anthropic")
        clear_layout(self.models_box)
        self.model_cards = []
        for m in p["models"]:
            mc = ModelCard(m)
            mc.clicked.connect(lambda mid=m[0]: self.pick_model(mid))
            self.models_box.addWidget(mc)
            self.model_cards.append(mc)
        cur = self.s.model
        known = any(m[0] == cur for m in p["models"])
        self.custom.setText("" if known else cur)
        self._mark_model(cur)
        self.refresh_dots()
        if save:
            self._save()

    def _mark_model(self, mid):
        for mc in self.model_cards:
            mc.set_selected(mc.mid == mid)

    def pick_model(self, mid: str):
        self.s.models[self.s.provider] = mid
        self.custom.setText("")
        self._mark_model(mid)
        self._save()

    def save_custom(self):
        mid = self.custom.text().strip()
        if mid:
            self.s.models[self.s.provider] = mid
            self._mark_model(mid)
            self._save()

    def save_key(self):
        self.s.api_keys[self.s.provider] = self.key.text().strip()
        self.refresh_dots()
        self._save()

    def save_base(self):
        url = self.base.text().strip()
        if url and url != PROVIDERS[self.s.provider]["base_url"]:
            self.s.base_urls[self.s.provider] = url
        else:
            self.s.base_urls.pop(self.s.provider, None)
        self._save()

    def save_updates(self, on: bool):
        self.s.check_updates = on
        self._save()

    def save_theme(self, i: int):
        self.s.theme = THEMES[i]
        self._save()
        self.theme_changed.emit()

    def save_level(self, lv: str):
        self.s.min_level = lv
        self._save()

    def save_general(self, *_):
        data = self.native.currentData()
        txt = self.native.currentText().strip()
        self.s.native_language = data if data and NATIVE_RU.get(data) == txt else (txt or "Russian")
        self.s.source_language = self.source.currentData() or "auto"
        self.s.chunk_chars = self.chunk.value()
        self.s.parallel = self.par.value()
        self._save()

    def refresh_dots(self):
        for name, b in self.prov_btns.items():
            ok = bool(self.s.api_keys.get(name)) or "localhost" in (PROVIDERS[name]["base_url"] or "")
            b.dot.setStyleSheet(f"background: {T.ACCENT if ok else T.BORDER_STRONG}; border-radius: 4px;")

    def _save(self):
        self.s.save()
        self.changed.emit()

    def test(self):
        self.save_key()
        self.save_base()
        self.test_btn.setEnabled(False)
        self.test_btn.setText("Проверяю…")
        self._ping = PingWorker(self.s)
        self._ping.result.connect(self._ping_done)
        self._ping.start()

    def _ping_done(self, ok: bool, msg: str):
        self.test_btn.setEnabled(True)
        self.test_btn.setText("Проверить")
        if ok:
            QMessageBox.information(self, "Работает", f"{self.s.provider} · {self.s.model} отвечает:\n{msg}")
        else:
            QMessageBox.warning(self, "Ошибка", msg)


class UpdateCheckWorker(QThread):
    result = Signal(object, str)  # info | None, error

    def run(self):
        try:
            self.result.emit(updater.fetch_latest(), "")
        except updater.UpdateError as e:
            self.result.emit(None, str(e))
        except Exception as e:  # noqa: BLE001
            self.result.emit(None, f"{type(e).__name__}: {e}")


class UpdateDownloadWorker(QThread):
    progress = Signal(int, int)
    done = Signal(str)  # unpacked folder with the new Gorilla.exe
    failed = Signal(str)

    def __init__(self, info: dict):
        super().__init__()
        self.info = info
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            z = updater.download(self.info, lambda d, n: self.progress.emit(d, n), lambda: self._cancel)
            self.done.emit(str(updater.unpack(z)))
        except updater.UpdateError as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001
            self.failed.emit(f"{type(e).__name__}: {e}")


class PingWorker(QThread):
    result = Signal(bool, str)

    def __init__(self, settings: Settings):
        super().__init__()
        self.s = settings

    def run(self):
        try:
            self.result.emit(True, ping(self.s))
        except Exception as e:  # noqa: BLE001
            self.result.emit(False, str(e))


# ================================================================ main window
class MainWindow(QMainWindow):
    def __init__(self, on_theme=None):
        super().__init__()
        self.on_theme = on_theme  # callback: the controller rebuilds the window with the new palette
        self.theme_pending = False
        self.settings = Settings.load()
        self.store = Store()
        self.worker: AnalyzeWorker | None = None
        self.film: dict | None = None  # {"path","title","lang","text_hash","params"}
        self.source_id: str | None = None
        self.pending_path: str | None = None
        self.prev_page = 0

        self.setWindowTitle("Gorilla — словарь фильма")
        self.setWindowIcon(app_icon())
        self.resize(1320, 840)
        self.setMinimumSize(940, 620)
        self.setAcceptDrops(True)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        rl = QVBoxLayout(root)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(0)
        self.header = Header()
        rl.addWidget(self.header)
        self.busy = QProgressBar()
        self.busy.setObjectName("Busy")
        self.busy.setTextVisible(False)
        self.busy.setFixedHeight(3)
        self.busy.hide()
        rl.addWidget(self.busy)
        self.pages = QStackedWidget()
        rl.addWidget(self.pages, 1)

        self.start = StartPage()
        self.model = WordsModel()
        native = lambda: self.settings.native_language  # noqa: E731
        self.work = QWidget()
        wl = QHBoxLayout(self.work)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)
        self.sidebar = Sidebar()
        wl.addWidget(self.sidebar)
        self.modes = QStackedWidget()
        self.listp = ListPage(self.model, native)
        self.cards = CardsPage(native, self.model.st)
        self.modes.addWidget(self.listp)
        self.modes.addWidget(self.cards)
        wl.addWidget(self.modes, 1)
        self.settings_page = SettingsPage(self.settings)
        for p in (self.start, self.work, self.settings_page):
            self.pages.addWidget(p)

        # wiring
        h = self.header
        h.open.clicked.connect(self.open_file)
        h.settings.clicked.connect(self.show_settings)
        h.export.clicked.connect(self.export)
        h.cancel.clicked.connect(self.cancel)
        h.home.clicked.connect(self.show_start)
        h.mode.changed.connect(self.set_mode)
        self.start.open_file.connect(self.open_file)
        self.start.open_folder.connect(self.open_folder)
        self.start.open_film.connect(self.open_film)
        self.start.remove_film.connect(self.remove_film)
        self.sidebar.open_film.connect(self.open_film)
        self.settings_page.back.connect(self.close_settings)
        self.settings_page.changed.connect(self.update_status)
        self.settings_page.theme_changed.connect(self.request_theme)
        self.settings_page.check_updates_now.connect(lambda: self.check_updates(manual=True))
        self.header.update_btn.clicked.connect(lambda: self.offer_update(self.update_info))
        self.update_info: dict | None = None
        self._upd_check = None
        self._upd_dl = None
        lp = self.listp
        lp.search.textChanged.connect(lambda t: self.set_filter(search=t.strip().lower()))
        lp.status.changed.connect(lambda i: self.set_filter(status=STATUS_FILTERS[i]))
        lp.kind.currentIndexChanged.connect(lambda _: self.set_filter(kind=lp.kind.currentData()))
        lp.sort.currentIndexChanged.connect(self.sort_changed)
        lp.head.sort_clicked.connect(self.header_sort)
        self._split_save = QTimer(self, singleShot=True, interval=400, timeout=self.save_split)
        lp.split.splitterMoved.connect(lambda *_: (self._split_save.start(), lp.resizeEvent(QResizeEvent(
            lp.size(), lp.size()))))
        lp.selection_changed.connect(self.show_detail)
        lp.view.customContextMenuRequested.connect(self.list_menu)
        lp.view.doubleClicked.connect(lambda _: self.open_dict())
        lp.detail.mark.connect(lambda st: self.mark_selected(st))
        self.cards.mark.connect(lambda it, st: self.mark([it], st))
        for keys, st in ((("1",), STATUS_KNOWN), (("2",), STATUS_LEARN), (("3",), STATUS_IGNORE),
                         (("0", "Backspace", "Delete"), STATUS_NEW)):
            for k in keys:
                sc = QShortcut(QKeySequence(k), lp.view)
                sc.setContext(Qt.WidgetShortcut)
                sc.activated.connect(lambda st=st: self.mark_selected(st))
        for k in ("Return", "Enter"):
            sc = QShortcut(QKeySequence(k), lp.view)
            sc.setContext(Qt.WidgetShortcut)
            sc.activated.connect(self.open_dict)
        QShortcut(QKeySequence.Open, self, activated=self.open_file)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.set_mode(0), lp.search.setFocus()))

        self.refresh_library()
        self.update_status()
        self.pages.setCurrentWidget(self.start)
        if not self.settings.api_key and "localhost" not in self.settings.base_url:
            QTimer.singleShot(400, lambda: self.header.status.setText("Сначала выбери ИИ и вставь ключ — ⚙ справа"))
        threading.Thread(target=preload, daemon=True).start()
        QTimer.singleShot(3000, lambda: self.check_updates(manual=False))

    # ---- pages
    def show_start(self):
        if self.pages.currentWidget() is self.settings_page:
            return
        self.refresh_library()
        self.pages.setCurrentWidget(self.start)
        self.header.mode.hide()
        self.header.export.hide()
        self.header.file.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        # narrow window (laptop, portrait monitor): hide the library column; it's on the start screen too
        self.sidebar.setVisible(self.width() >= 1260)

    def save_split(self):
        w = self.listp.split.sizes()[1]
        if w and w != self.settings.detail_width:
            self.settings.detail_width = w
            self.settings.save()

    def show_work(self):
        first = self.pages.currentWidget() is not self.work
        self.pages.setCurrentWidget(self.work)
        if first:
            total = sum(self.listp.split.sizes()) or self.listp.width()
            w = max(280, min(self.settings.detail_width, total - LIST_MIN_W))
            self.listp.split.setSizes([max(LIST_MIN_W, total - w), w])
        self.header.mode.show()
        self.header.export.show()
        self.header.file.show()

    def show_settings(self):
        self.prev_page = self.pages.currentIndex()
        self.header.hide()
        self.pages.setCurrentWidget(self.settings_page)

    def close_settings(self):
        self.header.show()
        self.pages.setCurrentIndex(self.prev_page)
        self.update_status()

    def set_mode(self, i: int):
        self.header.mode.set_index(i)
        if i == 1:
            deck = [it for it in self.model.view if self.model.st(it) in (STATUS_NEW, STATUS_LEARN)]
            if self.model.flt["status"] in ("known",):
                deck = list(self.model.view)
            self.cards.set_deck(deck)
            self.modes.setCurrentWidget(self.cards)
            self.cards.setFocus()
        else:
            self.model.rebuild()
            self.update_counts()
            self.modes.setCurrentWidget(self.listp)
            self.listp.view.setFocus()
            self.select_row(0)
        self.update_status()

    # ---- library
    def refresh_library(self):
        films = self.store.films()
        sts = self.store.statuses()
        self.start.refresh(films, sts)
        self.sidebar.refresh(films, sts, self.film["path"] if self.film else None)

    def remove_film(self, f: dict):
        self.store.remove_film(f["path"])
        self.refresh_library()

    def open_film(self, f: dict):
        if self.worker and self.worker.isRunning():
            self.header.status.setText("Дождись окончания разбора или нажми «Отмена»")
            return
        if f["items"] is not None:
            self.film = {k: f[k] for k in ("path", "title", "lang", "text_hash", "params")}
            self.show_items(f["items"], cached=True)
        elif Path(f["path"]).exists():
            self.load(f["path"])
        else:
            QMessageBox.warning(self, "Gorilla", f"Файл не найден:\n{f['path']}")

    # ---- open / analyze
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self.start.set_drag_hover(True)

    def dragLeaveEvent(self, e):
        self.start.set_drag_hover(False)

    def dropEvent(self, e):
        self.start.set_drag_hover(False)
        urls = [u.toLocalFile() for u in e.mimeData().urls()]
        dirs = [u for u in urls if Path(u).is_dir()]
        if dirs:
            self.add_folder(dirs[0])
        elif urls:
            self.load(urls[0])

    def open_file(self):
        exts = " ".join(f"*{x}" for x in sorted(SUB_EXT | VIDEO_EXT))
        path, _ = QFileDialog.getOpenFileName(self, "Фильм или субтитры", "", f"Фильмы и субтитры ({exts});;Все (*)")
        if path:
            self.load(path)

    def open_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Папка с сезоном")
        if d:
            self.add_folder(d)

    def add_folder(self, d: str):
        files = sorted(p for p in Path(d).iterdir() if p.suffix.lower() in VIDEO_EXT | SUB_EXT)
        videos = {p.stem for p in files if p.suffix.lower() in VIDEO_EXT}
        # subtitle files that belong to a video are picked up automatically when the video is opened
        files = [p for p in files if p.suffix.lower() in VIDEO_EXT or p.stem.split(".")[0] not in videos]
        if not files:
            QMessageBox.information(self, "Gorilla", "В папке нет видео или субтитров.")
            return
        for p in reversed(files):
            self.store.add_film(str(p), p.name)
        self.refresh_library()
        self.show_start()
        self.header.status.setText(f"Добавлено в библиотеку: {len(files)}. Открывай по одной.")

    def load(self, path: str):
        if self.worker and self.worker.isRunning():
            return
        self.source_id = None
        if Path(path).suffix.lower() in VIDEO_EXT:
            try:
                sources = list_sources(path)
            except SubtitleError as e:
                QMessageBox.warning(self, "Gorilla", str(e))
                return
            usable = [x for x in sources if x["usable"]]
            if sources and not usable:
                QMessageBox.warning(self, "Gorilla", "В видео нет текстовых субтитров:\n\n"
                                    + "\n".join(x["label"] for x in sources)
                                    + "\n\nСкачай .srt отдельно и открой его.")
                return
            if len(usable) > 1:
                labels = [x["label"] for x in usable]
                unusable = [x["label"] for x in sources if not x["usable"]]
                hint = "Какие субтитры разбирать?"
                if unusable:
                    hint += "\n(не подходят: " + "; ".join(unusable) + ")"
                choice, ok = QInputDialog.getItem(self, "Дорожка субтитров", hint, labels, 0, False)
                if not ok:
                    return
                self.source_id = usable[labels.index(choice)]["id"]
            elif usable:
                self.source_id = usable[0]["id"]
        self.pending_path = path
        self.analyze(force=False)

    def analyze(self, force: bool):
        if not self.pending_path:
            return
        self.worker = AnalyzeWorker(self.pending_path, self.settings, self.store, force, self.source_id)
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.warn.connect(lambda m: QMessageBox.warning(self, "Gorilla", m))
        self.worker.finished.connect(self.on_finished)
        self.header.open.setEnabled(False)
        self.header.cancel.show()
        self.busy.setRange(0, 0)
        self.busy.show()
        self.header.status.setText(f"Открываю {Path(self.pending_path).name}…")
        self.worker.start()

    def cancel(self):
        if self.worker:
            self.worker.cancel()
            self.header.status.setText("Отменяю… дожидаюсь уже отправленных запросов")

    def on_progress(self, done: int, total: int, msg: str):
        if total:
            self.busy.setRange(0, total)
            self.busy.setValue(done)
        self.header.status.setText(msg)

    def on_done(self, items: list, cached: bool, lang: str, h: str, params: str):
        p = Path(self.pending_path)
        if h:  # empty hash = partial result, not cached — don't point the library at it
            self.store.add_film(str(p), p.name, lang, h, params)
        self.film = {"path": str(p), "title": p.name, "lang": lang, "text_hash": h, "params": params}
        self.show_items(items, cached)

    def on_failed(self, msg: str):
        self.header.status.setText("Ошибка: " + msg.splitlines()[0])
        if msg != "Отменено.":
            QMessageBox.warning(self, "Gorilla", msg)

    def on_finished(self):
        self.header.open.setEnabled(True)
        self.header.cancel.hide()
        self.busy.hide()
        if self.theme_pending:
            self.theme_pending = False
            QTimer.singleShot(0, self.request_theme)

    # ---- updates
    def check_updates(self, manual: bool):
        import time

        s = self.settings
        if not manual and (not s.check_updates or time.time() - s.last_update_check < 12 * 3600):
            return
        if self._upd_check and self._upd_check.isRunning():
            return
        if manual:
            self.settings_page.check_now.setEnabled(False)
            self.settings_page.check_now.setText("Проверяю…")
        self._upd_check = UpdateCheckWorker()
        self._upd_check.result.connect(lambda info, err: self._update_checked(info, err, manual))
        self._upd_check.start()

    def _update_checked(self, info: dict | None, err: str, manual: bool):
        import time

        self.settings_page.check_now.setEnabled(True)
        self.settings_page.check_now.setText("Проверить сейчас")
        if err:
            if manual:
                QMessageBox.warning(self, "Обновления", err)
            return
        self.settings.last_update_check = time.time()
        self.settings.save()
        newer = updater.is_newer(info["tag"])
        if newer and (manual or info["version"] != self.settings.skip_version):
            self.show_update_button(info)
            if manual:
                self.offer_update(info)
        elif manual:
            QMessageBox.information(self, "Обновления", f"У тебя последняя версия — {__version__}.")

    def show_update_button(self, info: dict):
        self.update_info = info
        self.header.update_btn.setText(f"Обновить до {info['version']}")
        self.header.update_btn.show()

    def offer_update(self, info: dict | None):
        if not info:
            return
        ok, why = updater.can_self_update()
        box = QMessageBox(self)
        box.setWindowTitle("Обновление Gorilla")
        box.setIcon(QMessageBox.Information)
        box.setText(f"<b>Доступна версия {info['version']}</b> (у тебя {__version__})")
        notes = re.sub(r"\n?🤖 Generated with.*", "", info.get("notes", ""), flags=re.S).strip()
        box.setInformativeText((notes[:1200] + ("…" if len(notes) > 1200 else "")) +
                               ("" if ok else f"\n\nАвтоматически обновить нельзя: {why}."))
        b_now = box.addButton("Обновить сейчас" if ok else "Открыть страницу релиза", QMessageBox.AcceptRole)
        box.addButton("Позже", QMessageBox.RejectRole)
        b_skip = box.addButton("Пропустить версию", QMessageBox.DestructiveRole)
        box.exec()
        if box.clickedButton() is b_skip:
            self.settings.skip_version = info["version"]
            self.settings.save()
            self.header.update_btn.hide()
        elif box.clickedButton() is b_now:
            if ok:
                self.install_update(info)
            else:
                open_url(info["page"])

    def install_update(self, info: dict):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "Обновление", "Дождись окончания разбора фильма и попробуй снова.")
            return
        mb = max(1, round((info.get("size") or 0) / 2**20))
        dlg = QProgressDialog(f"Скачиваю Gorilla {info['version']} ({mb} МБ)…", "Отмена", 0, 100, self)
        dlg.setWindowTitle("Обновление")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        self._upd_dl = w = UpdateDownloadWorker(info)
        w.progress.connect(lambda d, n: dlg.setValue(int(d * 100 / n)) if n else None)
        dlg.canceled.connect(w.cancel)

        def done(new_dir: str):
            dlg.close()
            QMessageBox.information(self, "Обновление", f"Gorilla {info['version']} скачана. "
                                    "Приложение закроется, обновится и откроется снова — это пара секунд.")
            try:
                updater.launch_installer(Path(new_dir), info["version"])
            except OSError as e:
                QMessageBox.warning(self, "Обновление", f"Не удалось запустить установку: {e}")
                return
            QApplication.quit()

        def failed(msg: str):
            dlg.close()
            if msg != "Отменено.":
                QMessageBox.warning(self, "Обновление", msg + f"\n\nМожно скачать вручную: {info['page']}")

        w.done.connect(done)
        w.failed.connect(failed)
        w.start()

    # ---- theme
    def request_theme(self):
        if self.worker and self.worker.isRunning():
            self.theme_pending = True  # rebuilding the window mid-analysis would drop the worker
            return
        if self.on_theme:
            QTimer.singleShot(0, self.on_theme)

    def snapshot(self) -> dict:
        page = self.pages.currentWidget()
        return {
            "film": self.film, "items": self.model.items if self.film else None,
            "cached": getattr(self, "cached", False), "mode": self.header.mode.index(),
            "page": "settings" if page is self.settings_page else "work" if page is self.work else "start",
            "prev_page": self.prev_page, "geometry": self.saveGeometry(),
            "maximized": self.isMaximized(), "update_info": self.update_info,
        }

    def restore(self, st: dict):
        self.restoreGeometry(st["geometry"])
        if st["film"] and st["items"] is not None:
            self.film = st["film"]
            self.show_items(st["items"], st["cached"])
            self.set_mode(st["mode"])
        if st.get("update_info"):
            self.show_update_button(st["update_info"])
        if st["page"] == "settings":
            self.show_settings()
            self.prev_page = st["prev_page"]
        elif st["page"] == "start":
            self.show_start()

    def show_items(self, items: list, cached: bool):
        self.cached = cached
        self.model.set_items(items, self.store.statuses())
        self.listp.status.set_index(0)
        self.model.flt["status"] = "new"
        if self.model.counts()["new"] == 0:
            self.listp.status.set_index(3)
            self.model.flt["status"] = "all"
        self.model.rebuild()
        self.header.file.setText(self.film["title"])
        self.header.file.updateGeometry()
        self.refresh_library()
        self.show_work()
        self.set_mode(0)

    # ---- list
    def set_filter(self, **kw):
        self.model.flt.update(kw)
        self.model.rebuild()
        self.update_counts()
        self.select_row(0)

    def header_sort(self, col: str):
        cur = self.model.col_sort if self.model.mode == "column" else None
        desc = (not cur[1]) if cur and cur[0] == col else COLUMN_DEFAULT_DESC[col]
        self.model.col_sort = (col, desc)
        self.model.mode = "column"
        combo = self.listp.sort
        if combo.findData("column") < 0:
            combo.addItem("По колонке", "column")
        combo.blockSignals(True)
        combo.setCurrentIndex(combo.findData("column"))
        combo.blockSignals(False)
        self.listp.head.active = (col, desc)
        self.listp.head.update()
        self.model.rebuild()
        self.select_row(0)

    def sort_changed(self):
        mode = self.listp.sort.currentData()
        if mode == "column":
            if not self.model.col_sort:
                return
        else:
            self.listp.head.active = None
            self.listp.head.update()
        if mode == "shuffle":
            for it in self.model.items:
                it["rand"] = random.random()
        self.model.mode = mode
        self.model.rebuild()
        self.select_row(0)

    def select_row(self, row: int):
        v = self.listp.view
        n = self.model.rowCount()
        if n:
            idx = self.model.index(max(0, min(row, n - 1)))
            v.setCurrentIndex(idx)
            v.scrollTo(idx)
        self.show_detail()

    def show_detail(self):
        idx = self.listp.view.currentIndex()
        if idx.isValid() and idx.row() < len(self.model.view):
            it = self.model.view[idx.row()]
            self.listp.detail.show_item(it, self.model.st(it))
        else:
            self.listp.detail.show_item(None, STATUS_NEW)

    def update_counts(self):
        c = self.model.counts()
        self.listp.status.set_labels([f"Новые {c['new']}", f"Учу {c['learn']}", f"Знаю {c['known']}",
                                      f"Все {c['all']}"])
        mins = max(1, round(c["new"] * 6 / 60)) if c["new"] else 0
        tail = f" · примерно {plural(mins, 'минута', 'минуты', 'минут')} разобрать" if mins else ""
        self.listp.summary.setText(f"Показано {len(self.model.view)} · новых {c['new']} из {c['all']}{tail}")

    def mark(self, items: list[dict], st: str):
        src = self.film["title"] if self.film else ""
        for it in items:
            self.store.set_status(it, st, src)
            if st == STATUS_NEW:
                self.model.status.pop(it["key"], None)
            else:
                self.model.status[it["key"]] = st
        if self.modes.currentWidget() is self.listp:
            self.model.rebuild()
        self.update_counts()
        self.refresh_library()

    def mark_selected(self, st: str):
        items = self.listp.current_items()
        if not items:
            return
        row = self.listp.view.currentIndex().row()
        self.mark(items, st)
        # keep the cursor in place: the marked row usually leaves the filtered view
        still = [it for it in items if it in self.model.view]
        self.select_row(row + 1 if still else row)

    def open_dict(self):
        items = self.listp.current_items()
        if items:
            open_url(links(items[0]["term"], items[0].get("lang", "en"), self.settings.native_language)[0][1])

    def list_menu(self, pos):
        idx = self.listp.view.indexAt(pos)
        if not idx.isValid():
            return
        if not self.listp.view.selectionModel().isSelected(idx):
            self.listp.view.setCurrentIndex(idx)
        it = self.model.view[idx.row()]
        m = QMenu(self)
        m.addAction("Знаю · 1", lambda: self.mark_selected(STATUS_KNOWN))
        m.addAction("Учу · 2", lambda: self.mark_selected(STATUS_LEARN))
        m.addAction("Игнор · 3", lambda: self.mark_selected(STATUS_IGNORE))
        m.addAction("Сбросить · 0", lambda: self.mark_selected(STATUS_NEW))
        m.addSeparator()
        for name, url in links(it["term"], it.get("lang", "en"), self.settings.native_language):
            m.addAction(name, lambda u=url: open_url(u))
        m.addSeparator()
        m.addAction("Копировать", lambda: QApplication.clipboard().setText(
            f"{it['term']} — {it['translation']}\n{it['meaning']}\n«{it['example']}»"))
        m.addAction("Разобрать фильм заново (потратит токены)", self.reanalyze)
        m.exec(self.listp.view.viewport().mapToGlobal(pos))

    def reanalyze(self):
        if not self.film or not Path(self.film["path"]).exists():
            QMessageBox.information(self, "Gorilla", "Исходный файл не найден.")
            return
        if QMessageBox.question(self, "Заново?", "Отправить субтитры в ИИ ещё раз?") == QMessageBox.Yes:
            self.pending_path = self.film["path"]
            self.analyze(force=True)

    # ---- status line
    def update_status(self):
        if self.worker and self.worker.isRunning():
            return
        s = self.settings
        if self.pages.currentWidget() is self.work and self.modes.currentWidget() is self.cards and self.cards.deck:
            self.header.status.setText(f"Осталось примерно {plural(self.cards.remaining_minutes(), 'минута', 'минуты', 'минут')}")
            return
        bits = [s.provider, s.model]
        ch = cost_hint(s.model, s.preset)
        if ch:
            bits.append(ch)
        if self.pages.currentWidget() is self.work and getattr(self, "cached", False):
            bits.append("из кэша")
        if self.film and self.pages.currentWidget() is self.work:
            bits.append(LANGS.get(self.film.get("lang") or "en", LANGS["en"])[1])
        self.header.status.setText(" · ".join(bits))

    # ---- export
    def export(self):
        rows = list(self.model.view)
        if not rows:
            QMessageBox.information(self, "Экспорт", "Список пуст — поменяй фильтры.")
            return
        base = Path(self.film["title"]).stem if self.film else "gorilla"
        path, flt = QFileDialog.getSaveFileName(self, "Экспорт показанного списка", f"{base}.csv",
                                                "CSV для Excel (*.csv);;Anki — импорт текста (*.txt)")
        if not path:
            return
        if flt.startswith("Anki") or path.lower().endswith(".txt"):
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("#separator:tab\n#html:true\n")
                for it in rows:
                    back = f"<b>{html.escape(it['translation'])}</b><br>{html.escape(it['meaning'])}"
                    if it.get("note"):
                        back += f"<br><small>{html.escape(it['note'])}</small>"
                    back += f"<br><i>{html.escape(it['example'])}</i>"
                    f.write(f"{flat(it['term'])}\t{flat(back)}\n")
        else:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["term", "translation", "meaning", "kind", "cefr", "difficulty", "zipf", "count",
                            "example", "note", "status"])
                for it in rows:
                    w.writerow([safe_cell(it["term"]), safe_cell(it["translation"]), safe_cell(it["meaning"]),
                                it["kind"], it["cefr"], it["difficulty"], it["zipf"], it["count"],
                                safe_cell(it["example"]), safe_cell(it.get("note", "")), self.model.st(it)])
        self.header.status.setText(f"Экспортировано {len(rows)} → {Path(path).name}")

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)

    def event(self, e):
        if e.type() == QEvent.WindowActivate and self.pages.currentWidget() is self.start:
            self.refresh_library()
        return super().event(e)


# ================================================================ app controller (themes)
def system_is_dark() -> bool:
    try:
        return QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
    except AttributeError:  # Qt < 6.5
        return False


def set_dark_titlebar(w: QWidget, dark: bool) -> None:
    """Windows 10/11: dark window caption to match the theme (DWMWA_USE_IMMERSIVE_DARK_MODE)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # 20 on Win10 20H1+/Win11, 19 on older Win10
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(int(w.winId()), attr, ctypes.byref(val),
                                                          ctypes.sizeof(val)) == 0:
                break
    except Exception:  # noqa: BLE001 — cosmetic only
        pass


class GorillaApp:
    """Owns the main window; applies the theme (system / light / dark) and rebuilds the window on change."""

    def __init__(self, app: QApplication):
        self.app = app
        self.window: MainWindow | None = None
        try:
            app.styleHints().colorSchemeChanged.connect(self._system_changed)
        except AttributeError:
            pass

    def _dark(self) -> bool:
        mode = Settings.load().theme
        return mode == "dark" or (mode not in ("light", "dark") and system_is_dark())

    def _system_changed(self, *_):
        if Settings.load().theme not in ("light", "dark"):
            self.apply()

    def apply(self) -> MainWindow:
        dark = self._dark()
        T.apply(dark)
        self.app.setPalette(T.palette())
        self.app.setStyleSheet(T.QSS)
        old = self.window
        state = old.snapshot() if old else None
        w = MainWindow(on_theme=self.apply)
        if state:
            w.restore(state)
        if state and state["maximized"]:
            w.showMaximized()
        else:
            w.show()
        set_dark_titlebar(w, dark)
        self.window = w
        if old:
            old.on_theme = None
            old.hide()
            old.deleteLater()
        return w
