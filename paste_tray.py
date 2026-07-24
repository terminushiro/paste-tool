"""
paste_tray.py — AI作業用の一時コピペトレイ（PySide6 / 単一ファイル）

保存先:
    既定 ~/.paste_tray/   （環境変数 PASTE_TRAY_HOME で変更可）
        state.json   タブとスロットの構造
        assets/      画像・ファイルの実体

依存:
    pip install PySide6
実行:
    python paste_tray.py
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from library import Library
from library_window import LibraryWindow

from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDrag,
    QGuiApplication,
    QIcon,
    QImage,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStyle,
    QSystemTrayIcon,
    QTabBar,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QMenu,
)

# --------------------------------------------------------------------------
# 定数
# --------------------------------------------------------------------------

HOME = Path(os.environ.get("PASTE_TRAY_HOME", Path.home() / ".paste_tray"))
ASSETS = HOME / "assets"
STATE = HOME / "state.json"

TEXT_EXT = {
    "md", "markdown", "txt", "csv", "tsv", "json", "py", "js", "ts", "jsx",
    "tsx", "html", "css", "yml", "yaml", "log", "ini", "toml", "sql", "sh",
    "cfg", "env", "xml",
}
MAX_TEXT_BYTES = 2 * 1024 * 1024
PEEK_CHARS = 600

QSS = """
QWidget { background: #13161c; color: #e7ebf1; font-size: 13px; }
QMainWindow, QScrollArea, QScrollArea > QWidget > QWidget { background: #13161c; }

QTabWidget::pane { border: 0; border-top: 1px solid #232833; }
QTabBar::tab {
    background: transparent; color: #8b95a4;
    padding: 7px 14px; margin-right: 2px;
    border-bottom: 2px solid transparent;
}
QTabBar::tab:hover { color: #e7ebf1; }
QTabBar::tab:selected { color: #e7ebf1; border-bottom-color: #46d4c4; font-weight: 600; }
QPushButton#tabclose {
    background: transparent; border: 0; border-radius: 7px;
    color: #6d7684; font-size: 11px; padding: 0;
}
QPushButton#tabclose:hover { background: #e0736b; color: #22090a; }

QPushButton {
    background: #20252f; color: #e7ebf1;
    border: 1px solid #2a303b; border-radius: 7px;
    padding: 5px 11px;
}
QPushButton:hover { background: #262c37; border-color: #39414f; }
QPushButton#primary {
    background: #46d4c4; color: #082019; border: 0; font-weight: 600;
}
QPushButton#primary:hover { background: #5ee0d0; }
QPushButton#copy {
    background: #46d4c4; color: #082019; border: 0; font-weight: 600;
}
QPushButton#copy:hover { background: #5ee0d0; }
QPushButton#copy[state="done"] { background: #78d494; color: #08210f; }
QPushButton#copy[state="bad"]  { background: #e0736b; color: #22090a; }
QPushButton#ghost { background: transparent; padding: 5px 9px; }
QPushButton#ghost:hover { background: #20252f; }
QPushButton#del { background: transparent; border: 0; color: #8b95a4; padding: 4px 8px; }
QPushButton#del:hover { color: #e0736b; }

QFrame#card { background: #1a1e26; border: 1px solid #232833; border-radius: 11px; }
QFrame#card[flash="1"] { border-color: #78d494; }

QTextEdit {
    background: #20252f; color: #e7ebf1;
    border: 1px solid #2a303b; border-radius: 8px;
    padding: 7px 8px;
    font-family: Consolas, "SF Mono", Menlo, monospace;
    selection-background-color: #46d4c4; selection-color: #082019;
}
QTextEdit:focus { border-color: #39414f; }

QLabel#meta { color: #8b95a4; font-family: Consolas, monospace; font-size: 11px; }
QLabel#fname { font-size: 13px; }
QLabel#fsub  { color: #8b95a4; font-family: Consolas, monospace; font-size: 11px; }
QLabel#ext {
    background: #2a2233; color: #c9a5f0;
    border: 1px solid #3d3049; border-radius: 8px;
    font-family: Consolas, monospace; font-weight: bold; font-size: 11px;
}
QLabel#peek {
    background: #161a21; color: #8b95a4;
    border: 1px solid #2a303b; border-radius: 6px; padding: 7px 8px;
    font-family: Consolas, monospace; font-size: 11px;
}
QLabel#thumb { background: #20252f; border: 1px solid #2a303b; border-radius: 8px; }
QLabel#status { color: #8b95a4; font-family: Consolas, monospace; font-size: 11px; }
QLabel#hint { color: #8b95a4; font-size: 11.5px; }

QLineEdit {
    background: #20252f; color: #e7ebf1;
    border: 1px solid #2a303b; border-radius: 7px; padding: 6px 8px;
    selection-background-color: #46d4c4; selection-color: #082019;
}
QLineEdit:focus { border-color: #46d4c4; }
QLineEdit:disabled, QTextEdit:disabled, QComboBox:disabled {
    background: #171a20; color: #4a525e; border-color: #21262f;
}
QCheckBox:disabled { color: #4a525e; }
QPushButton:disabled {
    background: #171a20; color: #4a525e; border-color: #21262f;
}
QLineEdit#titleEdit { font-size: 15px; font-weight: 600; padding: 8px; }

QComboBox {
    background: #20252f; color: #e7ebf1;
    border: 1px solid #2a303b; border-radius: 7px; padding: 5px 8px;
}
QComboBox QAbstractItemView {
    background: #1a1e26; color: #e7ebf1;
    border: 1px solid #2a303b; selection-background-color: #2a303b;
}
QMenu { background: #1a1e26; border: 1px solid #2a303b; padding: 4px; }
QMenu::item { padding: 6px 22px 6px 12px; border-radius: 5px; }
QMenu::item:selected { background: #2a303b; }

QListWidget {
    background: #161a21; border: 1px solid #232833; border-radius: 8px;
    outline: 0; padding: 3px;
}
QListWidget::item { border-radius: 6px; padding: 2px; }
QListWidget::item:selected { background: #2a303b; }

QCheckBox { spacing: 6px; }

QFrame#pane { background: #1a1e26; border: 1px solid #232833; border-radius: 10px; }
QLabel#paneHead { color: #8b95a4; font-size: 11px; font-weight: 600; }
QLabel#rowTitle { font-size: 13px; }
QLabel#rowSub { color: #8b95a4; font-size: 11px; }
QLabel#empty { color: #6d7684; font-size: 12px; }
QLabel#avatar { border: 1px solid #39414f; border-radius: 6px; background: #20252f; }
QPushButton#rowPin { background: transparent; border: 0; color: #8b95a4; font-size: 14px; }
QPushButton#rowPin:hover { color: #46d4c4; }

QSplitter::handle { background: transparent; width: 8px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: #2a303b; border-radius: 5px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #39414f; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""


def uid() -> str:
    return uuid.uuid4().hex[:10]


def human_bytes(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1024 / 1024:.1f} MB"


def ext_of(name: str) -> str:
    return name.rsplit(".", 1)[-1].lower() if "." in name else "?"


# --------------------------------------------------------------------------
# モデル
# --------------------------------------------------------------------------


@dataclass
class Slot:
    id: str = field(default_factory=uid)
    kind: str = "text"          # text | image | file
    text: str = ""              # text本文 / fileのテキスト内容(読めた場合)
    asset: str = ""             # assets/ 配下の相対パス
    name: str = ""              # 元ファイル名
    size: int = 0
    w: int = 0
    h: int = 0

    @property
    def path(self) -> Path:
        return ASSETS / self.asset

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    @staticmethod
    def from_dict(d: dict) -> "Slot":
        s = Slot()
        for k, v in d.items():
            if hasattr(s, k):
                setattr(s, k, v)
        return s


@dataclass
class Tab:
    id: str = field(default_factory=uid)
    name: str = "メモ"
    slots: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name,
                "slots": [s.to_dict() for s in self.slots]}

    @staticmethod
    def from_dict(d: dict) -> "Tab":
        t = Tab(id=d.get("id", uid()), name=d.get("name", "メモ"))
        t.slots = [Slot.from_dict(s) for s in d.get("slots", [])]
        return t


class Store:
    def __init__(self) -> None:
        self.tabs: list[Tab] = []
        ASSETS.mkdir(parents=True, exist_ok=True)

    def load(self) -> None:
        if STATE.exists():
            try:
                raw = json.loads(STATE.read_text(encoding="utf-8"))
                self.tabs = [Tab.from_dict(t) for t in raw.get("tabs", [])]
            except Exception:
                self.tabs = []
        if not self.tabs:
            self.tabs = [Tab(name="メモ", slots=[Slot()])]

    def save(self) -> None:
        HOME.mkdir(parents=True, exist_ok=True)
        payload = {"tabs": [t.to_dict() for t in self.tabs]}
        tmp = STATE.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                       encoding="utf-8")
        tmp.replace(STATE)

    def gc_assets(self) -> None:
        """参照されていないassetsを削除する。"""
        used = {s.asset for t in self.tabs for s in t.slots if s.asset}
        for p in ASSETS.iterdir():
            if p.is_file() and p.name not in used:
                try:
                    p.unlink()
                except OSError:
                    pass


# --------------------------------------------------------------------------
# カード
# --------------------------------------------------------------------------


class DragLabel(QLabel):
    """クリップボードに載せるだけでなく、外部アプリへドラッグして渡せるラベル。"""

    def __init__(self, slot: Slot) -> None:
        super().__init__()
        self.slot = slot
        self._press: QPoint | None = None
        self.setCursor(Qt.OpenHandCursor)

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press = e.position().toPoint()

    def mouseMoveEvent(self, e) -> None:
        if self._press is None:
            return
        if (e.position().toPoint() - self._press).manhattanLength() < 12:
            return
        if not self.slot.asset or not self.slot.path.exists():
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(self.slot.path.resolve()))])
        drag = QDrag(self)
        drag.setMimeData(mime)
        if self.pixmap():
            drag.setPixmap(self.pixmap().scaledToWidth(120, Qt.SmoothTransformation))
        drag.exec(Qt.CopyAction)
        self._press = None

    def mouseReleaseEvent(self, e) -> None:
        self._press = None


class Card(QFrame):
    changed = Signal()
    removed = Signal(object)
    promoted = Signal(str)        # 本文をライブラリへ送る
    promoted_file = Signal(str)   # 添付ファイルとしてライブラリへ送る

    def __init__(self, slot: Slot) -> None:
        super().__init__()
        self.slot = slot
        self.setObjectName("card")
        self.setProperty("flash", "0")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 6)
        outer.setSpacing(6)

        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        outer.addLayout(self.body)

        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.meta = QLabel(objectName="meta")
        self.copy_btn = QPushButton("コピー", objectName="copy")
        self.copy_btn.clicked.connect(self.on_copy)
        foot.addWidget(self.meta, 1)
        foot.addWidget(self.copy_btn)

        if slot.kind == "text":
            clear = QPushButton("クリア", objectName="ghost")
            clear.clicked.connect(self.on_clear)
            foot.addWidget(clear)
        else:
            save = QPushButton("保存", objectName="ghost")
            save.clicked.connect(self.on_save_as)
            foot.addWidget(save)

        if slot.kind in ("text", "image", "file"):
            lib = QPushButton("→ライブラリ", objectName="ghost")
            lib.setToolTip("このメモをライブラリへ保存する（Ctrl+K で一覧）")
            lib.clicked.connect(self.on_promote)
            foot.addWidget(lib)

        delete = QPushButton("✕", objectName="del")
        delete.setToolTip("このスロットを削除")
        delete.clicked.connect(lambda: self.removed.emit(self))
        foot.addWidget(delete)
        outer.addLayout(foot)

        {"text": self.build_text,
         "image": self.build_image,
         "file": self.build_file}[slot.kind]()

    # -- build ---------------------------------------------------------
    def build_text(self) -> None:
        self.edit = QTextEdit()
        self.edit.setPlaceholderText("ここに貼り付け・入力")
        self.edit.setAcceptRichText(False)
        self.edit.setPlainText(self.slot.text)
        self.edit.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.edit.textChanged.connect(self.on_text_changed)
        self.edit.document().contentsChanged.connect(self.autogrow)
        self.body.addWidget(self.edit)
        self.refresh_meta()
        QTimer.singleShot(0, self.autogrow)

    def autogrow(self) -> None:
        """内容の高さに合わせて入力欄を伸縮させる（最小72px・最大420px）。"""
        doc = self.edit.document()
        doc.setTextWidth(self.edit.viewport().width())
        h = int(doc.size().height()) + 16
        self.edit.setFixedHeight(max(72, min(h, 420)))

    def build_image(self) -> None:
        self.thumb = DragLabel(self.slot)
        self.thumb.setObjectName("thumb")
        self.thumb.setAlignment(Qt.AlignCenter)
        self.thumb.setToolTip("外部アプリへドラッグできます")
        pm = QPixmap(str(self.slot.path))
        if not pm.isNull():
            if pm.width() > 460 or pm.height() > 320:
                pm = pm.scaled(460, 320, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self.thumb.setPixmap(pm)
        else:
            self.thumb.setText("画像を読み込めません")
        self.body.addWidget(self.thumb)
        self.meta.setText(f"{self.slot.w}×{self.slot.h} px · {human_bytes(self.slot.size)}")

    def build_file(self) -> None:
        row = QHBoxLayout()
        row.setSpacing(10)

        badge = DragLabel(self.slot)
        badge.setObjectName("ext")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(50, 50)
        badge.setText(ext_of(self.slot.name)[:4].upper())
        badge.setToolTip("外部アプリへドラッグできます")
        row.addWidget(badge)

        col = QVBoxLayout()
        col.setSpacing(2)
        fname = QLabel(self.slot.name, objectName="fname")
        fname.setWordWrap(True)
        has_text = bool(self.slot.text)
        sub = QLabel(
            f"{human_bytes(self.slot.size)} · "
            + ("中身コピー可" if has_text else "コピーでファイル本体を渡す"),
            objectName="fsub",
        )
        col.addWidget(fname)
        col.addWidget(sub)
        row.addLayout(col, 1)
        self.body.addLayout(row)

        if has_text:
            peek = QLabel(objectName="peek")
            body = self.slot.text[:PEEK_CHARS]
            if len(self.slot.text) > PEEK_CHARS:
                body += "\n…"
            peek.setText(body)
            peek.setWordWrap(True)
            peek.setMaximumHeight(120)
            peek.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            self.body.addWidget(peek)
            self.copy_btn.setText("中身コピー")

        self.meta.setText(ext_of(self.slot.name).upper())

    # -- behaviour -----------------------------------------------------
    def refresh_meta(self) -> None:
        n = len(self.slot.text)
        self.meta.setText(f"{n} 文字" if n else "空")

    def on_text_changed(self) -> None:
        self.slot.text = self.edit.toPlainText()
        self.refresh_meta()
        self.changed.emit()

    def on_clear(self) -> None:
        self.edit.clear()
        self.edit.setFocus()

    def on_promote(self) -> None:
        if self.slot.kind == "text":
            body = self.slot.text.strip()
            if not body:
                return self.pulse("中身が空", "bad")
            self.promoted.emit(body)
            return
        if not self.slot.path.exists():
            return self.pulse("実体がない", "bad")
        self.promoted_file.emit(str(self.slot.path.resolve()))

    def on_save_as(self) -> None:
        dest, _ = QFileDialog.getSaveFileName(self, "名前を付けて保存", self.slot.name)
        if dest:
            shutil.copyfile(self.slot.path, dest)

    def on_copy(self) -> None:
        cb = QGuiApplication.clipboard()
        try:
            if self.slot.kind == "text":
                if not self.slot.text:
                    return self.pulse("空です", "bad")
                cb.setText(self.slot.text)
            elif self.slot.kind == "image":
                img = QImage(str(self.slot.path))
                if img.isNull():
                    return self.pulse("読込失敗", "bad")
                cb.setImage(img)
            else:
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(self.slot.path.resolve()))])
                if self.slot.text:
                    mime.setText(self.slot.text)
                else:
                    mime.setText(self.slot.name)
                cb.setMimeData(mime)
            self.pulse("✓ コピー", "done")
        except Exception:
            self.pulse("コピー不可", "bad")

    def pulse(self, label: str, state: str) -> None:
        original = self.copy_btn.text()
        self.copy_btn.setText(label)
        self.copy_btn.setProperty("state", state)
        self.restyle(self.copy_btn)
        if state == "done":
            self.setProperty("flash", "1")
            self.restyle(self)

        def back() -> None:
            self.copy_btn.setText(original)
            self.copy_btn.setProperty("state", "")
            self.restyle(self.copy_btn)
            self.setProperty("flash", "0")
            self.restyle(self)

        QTimer.singleShot(900, back)

    @staticmethod
    def restyle(w: QWidget) -> None:
        w.style().unpolish(w)
        w.style().polish(w)


# --------------------------------------------------------------------------
# タブ本体
# --------------------------------------------------------------------------


class TabPage(QScrollArea):
    changed = Signal()
    promoted = Signal(str)
    promoted_file = Signal(str)

    def __init__(self, tab: Tab) -> None:
        super().__init__()
        self.tab = tab
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)

        host = QWidget()
        self.col = QVBoxLayout(host)
        self.col.setContentsMargins(12, 12, 12, 12)
        self.col.setSpacing(10)
        self.col.addStretch(1)
        self.setWidget(host)

        for slot in tab.slots:
            self._insert(slot)

    def _insert(self, slot: Slot) -> None:
        card = Card(slot)
        card.changed.connect(self.changed.emit)
        card.removed.connect(self.remove_card)
        card.promoted.connect(self.promoted.emit)
        card.promoted_file.connect(self.promoted_file.emit)
        self.col.insertWidget(self.col.count() - 1, card)

    def add_slot(self, slot: Slot | None = None) -> Slot:
        slot = slot or Slot()
        self.tab.slots.append(slot)
        self._insert(slot)
        self.changed.emit()
        QTimer.singleShot(0, lambda: self.verticalScrollBar().setValue(
            self.verticalScrollBar().maximum()))
        return slot

    def remove_card(self, card: Card) -> None:
        self.tab.slots = [s for s in self.tab.slots if s.id != card.slot.id]
        card.setParent(None)
        card.deleteLater()
        self.changed.emit()

    def clear_all(self) -> None:
        for card in self.findChildren(Card):
            card.setParent(None)
            card.deleteLater()
        self.tab.slots = []
        self.changed.emit()

    def free_text_slot(self) -> Slot | None:
        """空のテキストスロットがあれば再利用する。"""
        for card in self.findChildren(Card):
            if card.slot.kind == "text" and not card.slot.text:
                return card.slot
        return None

    def fill_text(self, text: str) -> None:
        for card in self.findChildren(Card):
            if card.slot is self.free_text_slot():
                card.edit.setPlainText(text)
                return
        slot = self.add_slot(Slot(kind="text", text=text))
        for card in self.findChildren(Card):
            if card.slot is slot:
                card.edit.setPlainText(text)


# --------------------------------------------------------------------------
# メインウィンドウ
# --------------------------------------------------------------------------


class Tray(QMainWindow):
    def __init__(self, store: Store) -> None:
        super().__init__()
        self.store = store
        self.setWindowTitle("コピペトレイ")
        self.resize(460, 760)
        self.setAcceptDrops(True)

        self.save_timer = QTimer(self, singleShot=True, interval=400)
        self.save_timer.timeout.connect(self.persist)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(8)

        bar = QHBoxLayout()
        bar.setSpacing(6)
        title = QLabel("コピペトレイ")
        title.setStyleSheet("font-weight:600;font-size:14px;")
        self.status = QLabel("", objectName="status")
        bar.addWidget(title)
        bar.addWidget(self.status)
        bar.addStretch(1)

        lib_btn = QPushButton("ライブラリ", objectName="ghost")
        lib_btn.setToolTip("保存したメモ・指示書・キャラ設定（Ctrl+K）")
        lib_btn.clicked.connect(self.open_library)
        bar.addWidget(lib_btn)

        self.pin = QPushButton("最前面", objectName="ghost", checkable=True)
        self.pin.toggled.connect(self.toggle_pin)
        add_slot = QPushButton("＋ スロット", objectName="primary")
        add_slot.clicked.connect(lambda: self.current().add_slot())
        bar.addWidget(self.pin)
        bar.addWidget(add_slot)
        lay.addLayout(bar)

        self.tabs = QTabWidget()
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self.tabs.tabBarDoubleClicked.connect(self.rename_tab)
        lay.addWidget(self.tabs, 1)

        add_tab = QPushButton("＋ タブ", objectName="ghost")
        add_tab.clicked.connect(self.new_tab)
        self.tabs.setCornerWidget(add_tab, Qt.TopRightCorner)

        hint = QLabel(
            "Ctrl+V で貼り付け / ファイルはドラッグ&ドロップ / "
            "画像・ファイルは外部へドラッグ可 / タブ名はダブルクリック",
            objectName="hint",
        )
        hint.setWordWrap(True)
        lay.addWidget(hint)

        for tab in store.tabs:
            self.mount(tab)

        QShortcut(QKeySequence.Paste, self, activated=self.paste_from_clipboard)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.new_tab)
        QShortcut(QKeySequence("Ctrl+N"), self, activated=lambda: self.current().add_slot())
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_library)

        self.setup_tray()

    # -- tabs ----------------------------------------------------------
    def mount(self, tab: Tab) -> None:
        page = TabPage(tab)
        page.changed.connect(self.touch)
        page.promoted.connect(self.open_library_with)
        page.promoted_file.connect(self.open_library_with_file)
        index = self.tabs.addTab(page, tab.name)

        close = QPushButton("✕", objectName="tabclose")
        close.setFixedSize(15, 15)
        close.setCursor(Qt.PointingHandCursor)
        close.setToolTip("タブを閉じる")
        close.clicked.connect(
            lambda _=False, p=page: self.close_tab(self.tabs.indexOf(p))
        )
        self.tabs.tabBar().setTabButton(index, QTabBar.RightSide, close)

    def current(self) -> TabPage:
        return self.tabs.currentWidget()

    def new_tab(self) -> None:
        tab = Tab(name=f"タブ {len(self.store.tabs) + 1}", slots=[])
        self.store.tabs.append(tab)
        self.mount(tab)
        self.tabs.setCurrentIndex(self.tabs.count() - 1)
        self.current().add_slot()
        self.touch()

    def close_tab(self, index: int) -> None:
        if self.tabs.count() == 1:
            QMessageBox.information(self, "コピペトレイ", "最後のタブは閉じられません。")
            return
        page: TabPage = self.tabs.widget(index)
        if page.tab.slots:
            ok = QMessageBox.question(
                self, "コピペトレイ",
                f"「{page.tab.name}」を中身ごと削除しますか？",
            )
            if ok != QMessageBox.Yes:
                return
        self.store.tabs = [t for t in self.store.tabs if t.id != page.tab.id]
        self.tabs.removeTab(index)
        page.deleteLater()
        self.touch()

    def rename_tab(self, index: int) -> None:
        page: TabPage = self.tabs.widget(index)
        name, ok = QInputDialog.getText(self, "タブ名", "新しい名前", text=page.tab.name)
        if ok and name.strip():
            page.tab.name = name.strip()
            self.tabs.setTabText(index, page.tab.name)
            self.touch()

    # -- ingest --------------------------------------------------------
    def store_bytes(self, data: bytes, suffix: str) -> str:
        name = f"{uid()}.{suffix}"
        (ASSETS / name).write_bytes(data)
        return name

    def add_image(self, img: QImage) -> None:
        asset = f"{uid()}.png"
        img.save(str(ASSETS / asset), "PNG")
        size = (ASSETS / asset).stat().st_size
        self.current().add_slot(
            Slot(kind="image", asset=asset, size=size, w=img.width(), h=img.height())
        )
        self.touch()

    def add_file(self, src: Path) -> None:
        if src.suffix.lower().lstrip(".") in {"png", "jpg", "jpeg", "bmp", "gif", "webp"}:
            img = QImage(str(src))
            if not img.isNull():
                return self.add_image(img)

        asset = f"{uid()}_{src.name}"
        shutil.copyfile(src, ASSETS / asset)
        size = (ASSETS / asset).stat().st_size

        text = ""
        if ext_of(src.name) in TEXT_EXT and size <= MAX_TEXT_BYTES:
            try:
                text = (ASSETS / asset).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                try:
                    text = (ASSETS / asset).read_text(encoding="cp932")
                except Exception:
                    text = ""

        self.current().add_slot(
            Slot(kind="file", asset=asset, name=src.name, size=size, text=text)
        )
        self.touch()

    def paste_from_clipboard(self) -> None:
        if isinstance(self.focusWidget(), QTextEdit):
            self.focusWidget().paste()
            return
        md = QGuiApplication.clipboard().mimeData()
        if md.hasImage():
            img = QGuiApplication.clipboard().image()
            if not img.isNull():
                return self.add_image(img)
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    self.add_file(Path(url.toLocalFile()))
            return
        if md.hasText() and md.text():
            self.current().fill_text(md.text())
            self.touch()

    # -- drag & drop ---------------------------------------------------
    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        md = e.mimeData()
        if md.hasUrls():
            for url in md.urls():
                if url.isLocalFile():
                    self.add_file(Path(url.toLocalFile()))
        elif md.hasImage():
            img = QImage(md.imageData())
            if not img.isNull():
                self.add_image(img)
        e.acceptProposedAction()

    # -- misc ----------------------------------------------------------
    def toggle_pin(self, on: bool) -> None:
        self.setWindowFlag(Qt.WindowStaysOnTopHint, on)
        self.show()

    def setup_tray(self) -> None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            self.tray_icon = None
            return
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileDialogDetailedView)
        self.setWindowIcon(icon)
        self.tray_icon = QSystemTrayIcon(icon, self)
        self.tray_icon.setToolTip("コピペトレイ")
        menu = QMenu()
        show = QAction("表示", self, triggered=self.showNormal)
        quit_ = QAction("終了", self, triggered=QApplication.quit)
        menu.addAction(show)
        menu.addSeparator()
        menu.addAction(quit_)
        self.tray_icon.setContextMenu(menu)
        self.tray_icon.activated.connect(
            lambda r: self.showNormal() if r == QSystemTrayIcon.Trigger else None
        )
        self.tray_icon.show()

    # -- library -------------------------------------------------------
    def library_window(self) -> LibraryWindow:
        if getattr(self, "_lib_win", None) is None:
            self._lib_win = LibraryWindow(Library(HOME), self)
        return self._lib_win

    def open_library(self) -> None:
        win = self.library_window()
        win.show()
        win.raise_()
        win.activateWindow()

    def open_library_with(self, body: str) -> None:
        self.library_window().add_from_text(body)

    def open_library_with_file(self, path: str) -> None:
        self.library_window().add_from_file(path)

    def touch(self) -> None:
        self.save_timer.start()

    def persist(self) -> None:
        try:
            self.store.save()
            self.store.gc_assets()
            self.status.setText("保存済み")
            QTimer.singleShot(1200, lambda: self.status.setText(""))
        except Exception as exc:
            self.status.setText(f"保存失敗: {exc}")

    def closeEvent(self, e) -> None:
        self.save_timer.stop()
        self.persist()
        super().closeEvent(e)


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("paste_tray")
    app.setStyleSheet(QSS)

    store = Store()
    store.load()

    win = Tray(store)
    win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
