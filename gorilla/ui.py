"""Qt GUI: list view + flash cards + settings."""
from __future__ import annotations

import csv
import random
import re
import threading
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
    QInputDialog, QSpinBox, QStackedWidget, QTableView, QTabWidget, QToolBar, QVBoxLayout, QWidget,
)

from .config import CEFR_LEVELS, PROVIDERS, Settings, model_label
from .extractor import KIND_RU, KINDS, extract, freq_label
from .languages import LANGS, UI_NAMES, detect, lang_from_tag, links
from .llm import LLMError, ping, preload
from .storage import STATUS_IGNORE, STATUS_KNOWN, STATUS_LEARN, STATUS_NEW, STATUS_RU, Store
from .subtitles import SUB_EXT, VIDEO_EXT, SubtitleError, list_sources, load_any

def app_icon() -> QIcon:
    pm = QPixmap(256, 256)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    f = QFont("Segoe UI Emoji")
    f.setPixelSize(200)
    p.setFont(f)
    p.drawText(pm.rect(), Qt.AlignCenter, "🦍")
    p.end()
    return QIcon(pm)


def open_url(url: str) -> None:
    QDesktopServices.openUrl(QUrl(url))


# ---------------------------------------------------------------- model
COLS = ["Статус", "Слово / выражение", "Тип", "CEFR", "Сложн.", "Частотность", "× в фильме",
        "Перевод", "Значение", "Пример"]
C_STATUS, C_TERM, C_KIND, C_CEFR, C_DIFF, C_FREQ, C_COUNT, C_TR, C_MEAN, C_EX = range(len(COLS))


class ItemsModel(QAbstractTableModel):
    def __init__(self, store: Store):
        super().__init__()
        self.store = store
        self.items: list[dict] = []
        self.status: dict[str, str] = {}

    def set_items(self, items: list[dict]) -> None:
        self.beginResetModel()
        self.items = items
        self.status = self.store.statuses()
        for it in self.items:
            it.setdefault("rand", random.random())
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[s]
        return None

    def st(self, it: dict) -> str:
        return self.status.get(it["key"], STATUS_NEW)

    def data(self, idx, role=Qt.DisplayRole):
        it = self.items[idx.row()]
        c = idx.column()
        st = self.st(it)
        if role == Qt.DisplayRole:
            return {
                C_STATUS: STATUS_RU[st],
                C_TERM: it["term"],
                C_KIND: KIND_RU.get(it["kind"], it["kind"]),
                C_CEFR: it["cefr"],
                C_DIFF: f"{it['difficulty']:.1f}",
                C_FREQ: freq_label(it["zipf"]) + (f" ({it['zipf']:.1f})" if it["zipf"] is not None else ""),
                C_COUNT: str(it["count"]),
                C_TR: it["translation"],
                C_MEAN: it["meaning"] + (f"  [{it['note']}]" if it.get("note") else ""),
                C_EX: it["example"],
            }[c]
        if role == Qt.UserRole:  # sort key
            return {
                C_STATUS: st, C_TERM: it["term"].lower(), C_KIND: it["kind"], C_CEFR: it["cefr"] or "Z",
                C_DIFF: it["difficulty"], C_FREQ: 99 if it["zipf"] is None else it["zipf"], C_COUNT: it["count"], C_TR: it["translation"],
                C_MEAN: it["meaning"], C_EX: it["order"],
            }[c]
        if role == Qt.ToolTipRole:
            parts = [f"<b>{it['term']}</b> — {it['translation']}", it["meaning"]]
            if it.get("note"):
                parts.append(f"<i>{it['note']}</i>")
            parts.append(f"«{it['example']}»")
            return "<br>".join(parts)
        if role == Qt.FontRole:
            f = QFont()
            if c == C_TERM:
                f.setBold(True)
            if st == STATUS_IGNORE:
                f.setItalic(True)
            return f
        if role == Qt.ForegroundRole and st in (STATUS_KNOWN, STATUS_IGNORE):
            return QColor(140, 140, 140)
        if role == Qt.BackgroundRole and st == STATUS_LEARN:
            return QColor(255, 200, 60, 60)
        return None

    def set_status(self, rows: list[int], status: str, source: str) -> None:
        for r in rows:
            it = self.items[r]
            self.store.set_status(it, status, source)
            if status == STATUS_NEW:
                self.status.pop(it["key"], None)
            else:
                self.status[it["key"]] = status
            self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLS) - 1))

    def reshuffle(self):
        for it in self.items:
            it["rand"] = random.random()


SORT_MODES = [
    ("Сложные сверху", "diff_desc"),
    ("Простые сверху", "diff_asc"),
    ("Редкие слова сверху", "rare"),
    ("Как в фильме", "order"),
    ("Чаще в фильме", "count"),
    ("Перемешать", "shuffle"),
    ("По алфавиту", "alpha"),
]


class Proxy(QSortFilterProxyModel):
    def __init__(self):
        super().__init__()
        self.hide_known = True
        self.search = ""
        self.kind = ""
        self.min_level = ""
        self.only_learn = False
        self.mode = "diff_desc"
        self.setSortRole(Qt.UserRole)

    def m(self) -> ItemsModel:
        return self.sourceModel()

    def filterAcceptsRow(self, row, parent):
        m = self.m()
        it = m.items[row]
        st = m.st(it)
        if self.only_learn and st != STATUS_LEARN:
            return False
        if self.hide_known and st in (STATUS_KNOWN, STATUS_IGNORE):
            return False
        if self.kind and it["kind"] != self.kind:
            return False
        if self.min_level and it["cefr"] and CEFR_LEVELS.index(it["cefr"]) < CEFR_LEVELS.index(self.min_level):
            return False
        if self.search:
            s = self.search
            if s not in it["term"].lower() and s not in it["translation"].lower() and s not in it["example"].lower():
                return False
        return True

    def lessThan(self, l, r):
        if self.mode == "column":
            return super().lessThan(l, r)
        a, b = self.m().items[l.row()], self.m().items[r.row()]
        key = {
            "diff_desc": lambda x: -x["difficulty"],
            "diff_asc": lambda x: x["difficulty"],
            "rare": lambda x: 99 if x["zipf"] is None else x["zipf"],
            "order": lambda x: x["order"],
            "count": lambda x: -x["count"],
            "shuffle": lambda x: x["rand"],
            "alpha": lambda x: x["term"].lower(),
        }[self.mode]
        return key(a) < key(b)

    def refilter(self):
        self.invalidateFilter()

    def resort(self):
        self.invalidate()
        self.sort(0 if self.mode != "column" else self.sortColumn(), Qt.AscendingOrder)


# ---------------------------------------------------------------- worker
class AnalyzeWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(list, bool)  # items, from_cache
    failed = Signal(str)

    def __init__(self, path: str, settings: Settings, store: Store, force: bool, source_id: str | None = None):
        super().__init__()
        self.path, self.settings, self.store, self.force = path, settings, store, force
        self.source_id = source_id
        self.lang = "en"
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.progress.emit(0, 0, "Читаю субтитры…")
            text, tag = load_any(self.path, self.source_id)
            s = self.settings
            if s.source_language in LANGS:
                self.lang = s.source_language
            else:
                self.lang = lang_from_tag(tag) or detect(text)
            h = self.store.text_hash(text)
            params = f"v3|{self.lang}|{s.provider}|{s.model}|{s.native_language}|{s.min_level}"
            if not self.force:
                cached = self.store.get_cache(h, params)
                if cached is not None:
                    self.done.emit(cached, True)
                    return
            n_words = len(text.split())
            self.progress.emit(0, 0, f"Субтитры: {len(text.splitlines())} строк, ~{n_words} слов, "
                                     f"язык: {LANGS[self.lang][1]}")
            items = extract(text, s, self.lang, progress=self.progress.emit, cancelled=lambda: self._cancel)
            if self._cancel:
                self.failed.emit("Отменено.")
                return
            self.store.put_cache(h, params, Path(self.path).name, items)
            self.done.emit(items, False)
        except (SubtitleError, LLMError) as e:
            self.failed.emit(str(e))
        except Exception as e:  # noqa: BLE001 — show anything unexpected instead of crashing the UI
            self.failed.emit(f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- settings dialog
class SettingsDialog(QDialog):
    def __init__(self, settings: Settings, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки Gorilla")
        self.setMinimumWidth(520)
        self.s = settings
        self.keys = dict(settings.api_keys)
        self.models = dict(settings.models)
        self.urls = dict(settings.base_urls)
        self.cur = settings.provider

        self.provider = QComboBox()
        self.provider.addItems(list(PROVIDERS))
        self.base_url = QLineEdit()
        self.model = QComboBox()
        self.model.setEditable(True)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.Password)
        show = QCheckBox("показать")
        show.toggled.connect(lambda on: self.key.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        key_row = QHBoxLayout()
        key_row.addWidget(self.key)
        key_row.addWidget(show)

        self.native = QComboBox()
        self.native.setEditable(True)
        self.native.addItems(["Russian", "Ukrainian", "Kazakh", "German", "Spanish", "Polish", "Turkish"])
        self.native.setCurrentText(settings.native_language)
        self.level = QComboBox()
        self.level.addItems(CEFR_LEVELS)
        self.level.setCurrentText(settings.min_level)
        self.chunk = QSpinBox()
        self.chunk.setRange(1500, 60000)
        self.chunk.setSingleStep(1000)
        self.chunk.setValue(settings.chunk_chars)
        self.par = QSpinBox()
        self.par.setRange(1, 16)
        self.par.setValue(settings.parallel)

        test = QPushButton("Проверить подключение")
        test.clicked.connect(self.test)

        form = QFormLayout()
        form.addRow("Провайдер ИИ", self.provider)
        form.addRow("Модель", self.model)
        form.addRow("API-ключ", key_row)
        form.addRow("Base URL", self.base_url)
        form.addRow("", test)
        form.addRow(QLabel(""))
        self.source = QComboBox()
        for code, name in UI_NAMES.items():
            self.source.addItem(name, code)
        self.source.setCurrentIndex(max(0, self.source.findData(settings.source_language)))
        form.addRow("Язык фильма", self.source)
        form.addRow("Родной язык (для перевода)", self.native)
        form.addRow("Одиночные слова от уровня", self.level)
        form.addRow("Размер фрагмента, символов", self.chunk)
        form.addRow("Параллельных запросов", self.par)
        hint = QLabel("Фразовые глаголы, идиомы и сленг берутся всегда, независимо от уровня.\n"
                      "Ключи хранятся локально: %APPDATA%\\Gorilla\\settings.json")
        hint.setStyleSheet("color: gray")
        form.addRow(hint)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(btns)

        self.provider.setCurrentText(self.cur)
        self._load_provider(self.cur)
        self.provider.currentTextChanged.connect(self._switch)

    def _load_provider(self, name: str):
        p = PROVIDERS[name]
        self.model.clear()
        for m in p["models"]:
            self.model.addItem(model_label(m))
        cur = self.models.get(name) or (p["models"][0][0] if p["models"] else "")
        labels = [model_label(m) for m in p["models"] if m[0] == cur]
        self.model.setCurrentText(labels[0] if labels else cur)
        self.key.setText(self.keys.get(name, ""))
        self.base_url.setText(self.urls.get(name) or p["base_url"])
        self.base_url.setEnabled(p["kind"] != "anthropic")

    def _stash(self, name: str):
        self.keys[name] = self.key.text().strip()
        self.models[name] = (self.model.currentText().strip().split() or [""])[0]  # id = first word
        url = self.base_url.text().strip()
        if url and url != PROVIDERS[name]["base_url"]:
            self.urls[name] = url
        else:
            self.urls.pop(name, None)

    def _switch(self, name: str):
        self._stash(self.cur)
        self.cur = name
        self._load_provider(name)

    def result_settings(self) -> Settings:
        self._stash(self.cur)
        s = self.s
        s.provider = self.cur
        s.api_keys, s.models, s.base_urls = self.keys, self.models, self.urls
        s.native_language = self.native.currentText().strip() or "Russian"
        s.source_language = self.source.currentData() or "auto"
        s.min_level = self.level.currentText()
        s.chunk_chars = self.chunk.value()
        s.parallel = self.par.value()
        return s

    def test(self):
        tmp = Settings(**{k: getattr(self.s, k) for k in Settings.__dataclass_fields__})
        self._stash(self.cur)
        tmp.provider, tmp.api_keys, tmp.models, tmp.base_urls = self.cur, dict(self.keys), dict(self.models), dict(self.urls)
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ans = ping(tmp)
            QMessageBox.information(self, "Ок", f"{tmp.provider} / {tmp.model} отвечает:\n{ans}")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "Ошибка", str(e))
        finally:
            QApplication.restoreOverrideCursor()


# ---------------------------------------------------------------- cards
class CardsView(QWidget):
    """One card at a time: term + example; reveal translation; mark known / learn / ignore."""

    marked = Signal(dict, str)

    def __init__(self, native_getter):
        super().__init__()
        self.native_getter = native_getter
        self.deck: list[dict] = []
        self.i = 0
        self.revealed = False

        self.counter = QLabel()
        self.counter.setAlignment(Qt.AlignCenter)
        self.counter.setStyleSheet("color: gray")
        self.term = QLabel()
        self.term.setAlignment(Qt.AlignCenter)
        self.term.setWordWrap(True)
        self.term.setStyleSheet("font-size: 34px; font-weight: 600")
        self.meta = QLabel()
        self.meta.setAlignment(Qt.AlignCenter)
        self.meta.setStyleSheet("color: gray; font-size: 14px")
        self.example = QLabel()
        self.example.setAlignment(Qt.AlignCenter)
        self.example.setWordWrap(True)
        self.example.setTextFormat(Qt.RichText)
        self.example.setStyleSheet("font-size: 17px; font-style: italic; margin: 12px 40px")
        self.answer = QLabel()
        self.answer.setAlignment(Qt.AlignCenter)
        self.answer.setWordWrap(True)
        self.answer.setTextFormat(Qt.RichText)
        self.answer.setStyleSheet("font-size: 18px; margin: 8px 40px")

        b_show = QPushButton("Показать перевод  [Пробел]")
        b_known = QPushButton("✓ Знаю  [→ / 1]")
        b_learn = QPushButton("★ Не знаю, учить  [← / 2]")
        b_ign = QPushButton("— Игнор  [3]")
        b_back = QPushButton("↶ Назад  [Backspace]")
        b_dict = QPushButton("Словари…")
        for b in (b_show, b_known, b_learn, b_ign, b_back, b_dict):
            b.setMinimumHeight(38)
        b_show.clicked.connect(self.reveal)
        b_known.clicked.connect(lambda: self.mark(STATUS_KNOWN))
        b_learn.clicked.connect(lambda: self.mark(STATUS_LEARN))
        b_ign.clicked.connect(lambda: self.mark(STATUS_IGNORE))
        b_back.clicked.connect(self.back)
        b_dict.clicked.connect(self.dict_menu)
        self.b_dict = b_dict

        row1 = QHBoxLayout()
        row1.addStretch()
        row1.addWidget(b_learn)
        row1.addWidget(b_show)
        row1.addWidget(b_known)
        row1.addStretch()
        row2 = QHBoxLayout()
        row2.addStretch()
        row2.addWidget(b_back)
        row2.addWidget(b_ign)
        row2.addWidget(b_dict)
        row2.addStretch()

        lay = QVBoxLayout(self)
        lay.addWidget(self.counter)
        lay.addStretch(2)
        lay.addWidget(self.term)
        lay.addWidget(self.meta)
        lay.addWidget(self.example)
        lay.addWidget(self.answer)
        lay.addStretch(3)
        lay.addLayout(row1)
        lay.addLayout(row2)

        for keys, fn in (
            (("Space",), self.reveal),
            (("Right", "1"), lambda: self.mark(STATUS_KNOWN)),
            (("Left", "2"), lambda: self.mark(STATUS_LEARN)),
            (("3",), lambda: self.mark(STATUS_IGNORE)),
            (("Backspace",), self.back),
        ):
            for k in keys:
                sc = QShortcut(QKeySequence(k), self)
                sc.setContext(Qt.WidgetWithChildrenShortcut)
                sc.activated.connect(fn)

    def set_deck(self, items: list[dict]):
        self.deck = items
        self.i = 0
        self.show_card()

    def current(self) -> dict | None:
        return self.deck[self.i] if 0 <= self.i < len(self.deck) else None

    def show_card(self):
        self.revealed = False
        it = self.current()
        self.b_dict.setEnabled(it is not None)
        if not it:
            self.counter.setText(f"{len(self.deck)} / {len(self.deck)}")
            self.term.setText("Карточки закончились 🦍" if self.deck else "Нет карточек")
            self.meta.setText("Открой файл или поменяй фильтры во вкладке «Список»." if not self.deck else
                              "Можно смотреть фильм. Или вернуться во «Список».")
            self.example.clear()
            self.answer.clear()
            return
        self.counter.setText(f"{self.i + 1} / {len(self.deck)}")
        self.term.setText(it["term"])
        self.meta.setText(" · ".join(x for x in (KIND_RU.get(it["kind"], it["kind"]), it["cefr"],
                                                  freq_label(it["zipf"]) if it["zipf"] is not None else "",
                                                  f"× {it['count']} в фильме") if x))
        ex = it["example"].replace("<", "&lt;")
        first = it["term"].split()[0]
        ex = re.sub(rf"\b({re.escape(first[:max(3, len(first) - 2)])}\w*)", r"<b>\1</b>", ex, count=1, flags=re.I)
        self.example.setText(f"«{ex}»" if ex else "")
        self.answer.setText("<span style='color:gray'>…</span>")

    def reveal(self):
        it = self.current()
        if not it:
            return
        self.revealed = True
        note = f"<br><span style='color:gray'>{it['note']}</span>" if it.get("note") else ""
        self.answer.setText(f"<b>{it['translation']}</b><br><span style='font-size:15px'>{it['meaning']}</span>{note}")

    def mark(self, status: str):
        it = self.current()
        if not it:
            return
        self.marked.emit(it, status)
        self.i += 1
        self.show_card()

    def back(self):
        if self.i > 0:
            self.i -= 1
            self.show_card()

    def dict_menu(self):
        it = self.current()
        if not it:
            return
        menu = QMenu(self)
        for name, url in links(it["term"], it.get("lang", "en"), self.native_getter()):
            menu.addAction(name, lambda u=url: open_url(u))
        menu.exec(self.b_dict.mapToGlobal(self.b_dict.rect().bottomLeft()))


# ---------------------------------------------------------------- main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = Settings.load()
        self.store = Store()
        self.path: str | None = None
        self.worker: AnalyzeWorker | None = None

        self.setWindowTitle("Gorilla — словарь фильма")
        self.setWindowIcon(app_icon())
        self.resize(1280, 780)
        self.setAcceptDrops(True)

        # toolbar
        tb = QToolBar()
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.addToolBar(tb)
        self.a_open = QAction("📂 Открыть фильм / субтитры", self, shortcut=QKeySequence.Open, triggered=self.open_file)
        self.a_redo = QAction("↻ Анализировать заново", self, triggered=lambda: self.analyze(force=True))
        self.a_cancel = QAction("✕ Отмена", self, triggered=self.cancel)
        self.a_export = QAction("⤓ Экспорт", self, triggered=self.export)
        self.a_settings = QAction("⚙ Настройки", self, triggered=self.open_settings)
        for a in (self.a_open, self.a_redo, self.a_cancel, self.a_export, self.a_settings):
            tb.addAction(a)
        self.a_cancel.setEnabled(False)
        self.a_redo.setEnabled(False)
        self.provider_lbl = QLabel()
        self.provider_lbl.setStyleSheet("color: gray; padding-left: 16px")
        tb.addWidget(self.provider_lbl)

        # filters
        self.search = QLineEdit(placeholderText="Поиск…")
        self.search.setClearButtonEnabled(True)
        self.kind = QComboBox()
        self.kind.addItem("Все типы", "")
        for k in KINDS:
            self.kind.addItem(KIND_RU[k], k)
        self.level = QComboBox()
        self.level.addItem("Любой уровень", "")
        for lv in CEFR_LEVELS:
            self.level.addItem(f"от {lv}", lv)
        self.sort = QComboBox()
        for title, key in SORT_MODES:
            self.sort.addItem(title, key)
        self.hide_known = QCheckBox("Скрыть «знаю» и «игнор»")
        self.hide_known.setChecked(self.settings.hide_known)
        self.only_learn = QCheckBox("Только «учить»")
        self.counter = QLabel()
        frow = QHBoxLayout()
        frow.addWidget(self.search, 2)
        frow.addWidget(self.kind)
        frow.addWidget(self.level)
        frow.addWidget(QLabel("Сортировка:"))
        frow.addWidget(self.sort)
        frow.addWidget(self.hide_known)
        frow.addWidget(self.only_learn)
        frow.addStretch()
        frow.addWidget(self.counter)

        # table
        self.model = ItemsModel(self.store)
        self.proxy = Proxy()
        self.proxy.setSourceModel(self.model)
        self.proxy.hide_known = self.settings.hide_known
        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.table_menu)
        self.table.doubleClicked.connect(self.open_default_dict)
        self.table.setSortingEnabled(False)
        hh = self.table.horizontalHeader()
        hh.setSectionsClickable(True)
        hh.sectionClicked.connect(self.header_sort)
        for c, w in ((C_STATUS, 80), (C_TERM, 220), (C_KIND, 100), (C_CEFR, 50), (C_DIFF, 60), (C_FREQ, 140),
                     (C_COUNT, 80), (C_TR, 200), (C_MEAN, 300)):
            self.table.setColumnWidth(c, w)
        hh.setSectionResizeMode(C_EX, QHeaderView.Stretch)
        for keys, st in ((("1",), STATUS_KNOWN), (("2",), STATUS_LEARN), (("3",), STATUS_IGNORE),
                         (("0", "Backspace"), STATUS_NEW)):
            for k in keys:
                sc = QShortcut(QKeySequence(k), self.table)
                sc.setContext(Qt.WidgetShortcut)
                sc.activated.connect(lambda s=st: self.mark_selected(s))
        sc = QShortcut(QKeySequence("Return"), self.table)
        sc.setContext(Qt.WidgetShortcut)
        sc.activated.connect(lambda: self.open_default_dict(self.table.currentIndex()))

        hint = QLabel("Клавиши: <b>1</b> знаю · <b>2</b> учить · <b>3</b> игнор · <b>0</b> сброс · "
                      "<b>Enter</b>/двойной клик — Cambridge · правый клик — другие словари")
        hint.setStyleSheet("color: gray")

        list_tab = QWidget()
        ll = QVBoxLayout(list_tab)
        ll.addLayout(frow)
        ll.addWidget(self.table)
        ll.addWidget(hint)

        self.cards = CardsView(lambda: self.settings.native_language)
        self.cards.marked.connect(self.card_marked)

        self.tabs = QTabWidget()
        self.tabs.addTab(list_tab, "Список")
        self.tabs.addTab(self.cards, "Карточки")
        self.tabs.currentChanged.connect(self.tab_changed)

        self.empty = QLabel("🦍\n\nПеретащи сюда файл фильма (.mkv, .mp4) или субтитры (.srt, .vtt, .ass)\n"
                            "или нажми «Открыть»")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setStyleSheet("font-size: 18px; color: gray")

        self.stack = QStackedWidget()
        self.stack.addWidget(self.empty)
        self.stack.addWidget(self.tabs)
        self.setCentralWidget(self.stack)

        self.status_lbl = QLabel()
        self.bar = QProgressBar()
        self.bar.setMaximumWidth(260)
        self.bar.hide()
        self.statusBar().addWidget(self.status_lbl, 1)
        self.statusBar().addPermanentWidget(self.bar)

        self.search.textChanged.connect(self.filters_changed)
        self.kind.currentIndexChanged.connect(self.filters_changed)
        self.level.currentIndexChanged.connect(self.filters_changed)
        self.hide_known.toggled.connect(self.filters_changed)
        self.only_learn.toggled.connect(self.filters_changed)
        self.sort.currentIndexChanged.connect(self.sort_changed)
        self.update_provider_label()
        self.update_counter()

        if not self.settings.api_key and "localhost" not in self.settings.base_url:
            self.status_lbl.setText("Сначала укажи провайдера и API-ключ в ⚙ Настройках.")
        # warm up the slow SDK imports in the background so the first analysis doesn't stall
        threading.Thread(target=preload, daemon=True).start()

    # ---- file / analysis
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        urls = e.mimeData().urls()
        if urls:
            self.load(urls[0].toLocalFile())

    def open_file(self):
        exts = " ".join(f"*{x}" for x in sorted(SUB_EXT | VIDEO_EXT))
        path, _ = QFileDialog.getOpenFileName(self, "Фильм или субтитры", "", f"Фильмы и субтитры ({exts});;Все (*)")
        if path:
            self.load(path)

    def load(self, path: str):
        self.source_id = None
        if Path(path).suffix.lower() in VIDEO_EXT:
            try:
                sources = list_sources(path)
            except SubtitleError as e:
                QMessageBox.warning(self, "Gorilla", str(e))
                return
            usable = [x for x in sources if x["usable"]]
            if len(usable) > 1 or (sources and not usable):
                if not usable:
                    QMessageBox.warning(self, "Gorilla", "В видео нет текстовых субтитров:\n\n"
                                        + "\n".join(x["label"] for x in sources)
                                        + "\n\nСкачай .srt отдельно и открой его.")
                    return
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
        self.path = path
        self.a_redo.setEnabled(True)
        self.analyze(force=False)

    def analyze(self, force: bool):
        if not self.path or (self.worker and self.worker.isRunning()):
            return
        if force and QMessageBox.question(
            self, "Заново?", "Отправить субтитры в ИИ ещё раз (потратит токены)?") != QMessageBox.Yes:
            return
        self.setWindowTitle(f"Gorilla — {Path(self.path).name}")
        self.worker = AnalyzeWorker(self.path, self.settings, self.store, force, getattr(self, "source_id", None))
        self.worker.progress.connect(self.on_progress)
        self.worker.done.connect(self.on_done)
        self.worker.failed.connect(self.on_failed)
        self.worker.finished.connect(self.on_finished)
        self.a_open.setEnabled(False)
        self.a_cancel.setEnabled(True)
        self.bar.setRange(0, 0)
        self.bar.show()
        self.worker.start()

    def cancel(self):
        if self.worker:
            self.worker.cancel()
            self.status_lbl.setText("Отменяю… (дожидаюсь уже отправленных запросов)")

    def on_progress(self, done: int, total: int, msg: str):
        if total:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        self.status_lbl.setText(msg)

    def on_done(self, items: list, cached: bool):
        self.model.set_items(items)
        self.stack.setCurrentWidget(self.tabs)
        self.proxy.resort()
        self.update_counter()
        st = self.model.status
        new = sum(1 for it in items if it["key"] not in st)
        self.status_lbl.setText(
            f"{Path(self.path).name} ({LANGS.get(self.worker.lang, LANGS['en'])[1]}): {len(items)} слов и выражений, "
            f"из них новых для тебя — {new}" + ("  (из кэша, токены не потрачены)" if cached else ""))
        if self.tabs.currentWidget() is self.cards:
            self.tab_changed()

    def on_failed(self, msg: str):
        self.status_lbl.setText("Ошибка: " + msg.splitlines()[0])
        QMessageBox.warning(self, "Gorilla", msg)

    def on_finished(self):
        self.a_open.setEnabled(True)
        self.a_cancel.setEnabled(False)
        self.bar.hide()

    # ---- filters / sort
    def filters_changed(self):
        p = self.proxy
        p.search = self.search.text().strip().lower()
        p.kind = self.kind.currentData()
        p.min_level = self.level.currentData()
        p.hide_known = self.hide_known.isChecked()
        p.only_learn = self.only_learn.isChecked()
        if self.settings.hide_known != p.hide_known:
            self.settings.hide_known = p.hide_known
            self.settings.save()
        p.refilter()
        self.update_counter()

    def sort_changed(self):
        mode = self.sort.currentData()
        if mode == "shuffle":
            self.model.reshuffle()
        self.proxy.mode = mode
        self.proxy.resort()
        self.table.horizontalHeader().setSortIndicatorShown(False)

    def header_sort(self, col: int):
        hh = self.table.horizontalHeader()
        order = Qt.DescendingOrder if (self.proxy.mode == "column" and self.proxy.sortColumn() == col
                                       and self.proxy.sortOrder() == Qt.AscendingOrder) else Qt.AscendingOrder
        self.proxy.mode = "column"
        self.proxy.sort(col, order)
        hh.setSortIndicatorShown(True)
        hh.setSortIndicator(col, order)

    def update_counter(self):
        total = len(self.model.items)
        st = self.model.status
        known = sum(1 for it in self.model.items if st.get(it["key"]) in (STATUS_KNOWN, STATUS_IGNORE))
        c = self.store.counts()
        self.counter.setText(
            f"Показано {self.proxy.rowCount()} из {total} · уже знаешь {known} · "
            f"в базе: знаю {c.get(STATUS_KNOWN, 0)}, учить {c.get(STATUS_LEARN, 0)}")

    def update_provider_label(self):
        s = self.settings
        src = "язык фильма: авто" if s.source_language not in LANGS else f"язык фильма: {LANGS[s.source_language][1]}"
        self.provider_lbl.setText(
            f"ИИ: {s.provider} · {s.model} · {src} · перевод: {s.native_language} · слова от {s.min_level}")

    # ---- marking
    def selected_rows(self) -> list[int]:
        return sorted({self.proxy.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()})

    def mark_selected(self, status: str):
        rows = self.selected_rows()
        if not rows:
            return
        cur = self.table.currentIndex().row()
        self.model.set_status(rows, status, Path(self.path or "").name)
        self.proxy.refilter()
        self.update_counter()
        # keep the cursor roughly where it was so you can mark rapidly with the keyboard
        n = self.proxy.rowCount()
        if n:
            r = min(cur if self.proxy.hide_known and status in (STATUS_KNOWN, STATUS_IGNORE) else cur + 1, n - 1)
            self.table.selectRow(max(r, 0))

    def card_marked(self, item: dict, status: str):
        row = self.model.items.index(item)
        self.model.set_status([row], status, Path(self.path or "").name)
        self.update_counter()

    def tab_changed(self, *_):
        if self.tabs.currentWidget() is self.cards:
            self.proxy.refilter()
            deck = [self.model.items[self.proxy.mapToSource(self.proxy.index(r, 0)).row()]
                    for r in range(self.proxy.rowCount())]
            deck = [it for it in deck if self.model.st(it) in (STATUS_NEW, STATUS_LEARN)]
            self.cards.set_deck(deck)
            self.cards.setFocus()
        else:
            self.proxy.refilter()
            self.update_counter()

    # ---- dictionaries
    def open_default_dict(self, idx: QModelIndex):
        if idx.isValid():
            it = self.model.items[self.proxy.mapToSource(idx).row()]
            open_url(links(it["term"], it.get("lang", "en"), self.settings.native_language)[0][1])

    def table_menu(self, pos):
        idx = self.table.indexAt(pos)
        if not idx.isValid():
            return
        it = self.model.items[self.proxy.mapToSource(idx).row()]
        menu = QMenu(self)
        menu.addAction("✓ Знаю  [1]", lambda: self.mark_selected(STATUS_KNOWN))
        menu.addAction("★ Учить  [2]", lambda: self.mark_selected(STATUS_LEARN))
        menu.addAction("— Игнор  [3]", lambda: self.mark_selected(STATUS_IGNORE))
        menu.addAction("Сбросить  [0]", lambda: self.mark_selected(STATUS_NEW))
        menu.addSeparator()
        for name, url in links(it["term"], it.get("lang", "en"), self.settings.native_language):
            menu.addAction(f"🔗 {name}", lambda u=url: open_url(u))
        menu.addSeparator()
        menu.addAction("Копировать", lambda: QApplication.clipboard().setText(
            f"{it['term']} — {it['translation']}\n{it['meaning']}\n«{it['example']}»"))
        menu.exec(self.table.viewport().mapToGlobal(pos))

    # ---- settings / export
    def open_settings(self):
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            self.settings = dlg.result_settings()
            self.settings.save()
            self.update_provider_label()
            self.status_lbl.setText("Настройки сохранены.")

    def export(self):
        rows = [self.model.items[self.proxy.mapToSource(self.proxy.index(r, 0)).row()]
                for r in range(self.proxy.rowCount())]
        if not rows:
            QMessageBox.information(self, "Экспорт", "Нечего экспортировать — список пуст (проверь фильтры).")
            return
        base = Path(self.path).stem if self.path else "gorilla"
        path, flt = QFileDialog.getSaveFileName(
            self, "Экспорт видимого списка", f"{base}.csv",
            "CSV для Excel (*.csv);;Anki — импорт текста (*.txt)")
        if not path:
            return
        if flt.startswith("Anki") or path.lower().endswith(".txt"):
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write("#separator:tab\n#html:true\n")
                for it in rows:
                    back = f"<b>{it['translation']}</b><br>{it['meaning']}"
                    if it.get("note"):
                        back += f"<br><small>{it['note']}</small>"
                    back += f"<br><i>{it['example']}</i>"
                    f.write(f"{it['term']}\t{back.replace(chr(9), ' ')}\n")
        else:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.writer(f, delimiter=";")
                w.writerow(["term", "translation", "meaning", "kind", "cefr", "difficulty", "zipf",
                            "count", "example", "note", "status"])
                for it in rows:
                    w.writerow([it["term"], it["translation"], it["meaning"], it["kind"], it["cefr"],
                                it["difficulty"], it["zipf"], it["count"], it["example"], it.get("note", ""),
                                self.model.st(it)])
        self.status_lbl.setText(f"Экспортировано {len(rows)} → {path}")

    def closeEvent(self, e):
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        super().closeEvent(e)
