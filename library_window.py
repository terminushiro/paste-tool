"""
library_window.py — ライブラリの3ペインUI

左   : 種別 / タグ / ステータスの絞り込み
中央 : メモ一覧（チェックを入れたものが再現パックの材料になる）
右   : 選択したメモの編集
上   : 検索・新規作成（テンプレ選択）・再現パック生成
"""

from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from PySide6.QtCore import QMimeData, QSize, Qt, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QDesktopServices,
    QDrag,
    QFontMetrics,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPixmap,
    QShortcut,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


class ElidedLabel(QLabel):
    """はみ出す分を「…」で省略する。幅を主張しないのでペインを自由に縮められる。"""

    def __init__(self, text: str = "", **kw) -> None:
        super().__init__(**kw)
        self._full = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setToolTip(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full = text
        self.setToolTip(text)
        self._redraw()

    def resizeEvent(self, e) -> None:
        self._redraw()
        super().resizeEvent(e)

    def _redraw(self) -> None:
        fm = QFontMetrics(self.font())
        super().setText(fm.elidedText(self._full, Qt.ElideRight, max(self.width() - 2, 20)))

from library import KINDS, PACK_TEMPLATE, STATUSES, TEMPLATES, Library, Note, build_pack


# --------------------------------------------------------------------------
# 一覧の行
# --------------------------------------------------------------------------


class NoteRow(QWidget):
    toggled = Signal()
    copied = Signal(object)
    pinned = Signal(object)

    THUMB = 38

    def __init__(self, note: Note, thumb: QPixmap | None = None) -> None:
        super().__init__()
        self.note = note
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 5)
        lay.setSpacing(8)

        self.check = QCheckBox()
        self.check.setToolTip("再現パックに含める")
        self.check.stateChanged.connect(lambda _: self.toggled.emit())
        lay.addWidget(self.check)

        if thumb is not None:
            avatar = QLabel(objectName="avatar")
            avatar.setFixedSize(self.THUMB, self.THUMB)
            avatar.setPixmap(thumb)
            avatar.setScaledContents(True)
            avatar.setToolTip(note.files[0] if note.files else "")
            lay.addWidget(avatar)

        col = QVBoxLayout()
        col.setSpacing(1)
        title = ElidedLabel(note.title, objectName="rowTitle")
        tags = " ".join(f"#{t}" for t in note.tags)
        stamp = note.updated[:16].replace("T", " ")
        sub = ElidedLabel(
            f"{note.kind_label} · {stamp} · {note.status_label}"
            + (f" · {tags}" if tags else ""),
            objectName="rowSub",
        )
        col.addWidget(title)
        col.addWidget(sub)
        lay.addLayout(col, 1)

        self.pin_btn = QPushButton("★" if note.pinned else "☆", objectName="rowPin")
        self.pin_btn.setFixedWidth(26)
        self.pin_btn.setToolTip("上部に固定")
        self.pin_btn.clicked.connect(lambda: self.pinned.emit(self.note))
        lay.addWidget(self.pin_btn)

        copy = QPushButton("コピー", objectName="copy")
        copy.clicked.connect(lambda: self.copied.emit(self.note))
        lay.addWidget(copy)


class AttachmentView(QListWidget):
    """添付のサムネイル一覧。外部アプリへドラッグして持ち出せる。"""

    dropped = Signal(list)   # list[Path]

    def __init__(self) -> None:
        super().__init__()
        self.setViewMode(QListWidget.IconMode)
        self.setIconSize(QSize(84, 84))
        self.setGridSize(QSize(104, 116))
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setSpacing(4)
        self.setFixedHeight(150)
        self.setWordWrap(True)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setToolTip("ダブルクリックで開く / 外部へドラッグできる / ここに落として追加")

    # -- 外部へ持ち出す
    def startDrag(self, actions) -> None:
        paths = [i.data(Qt.UserRole) for i in self.selectedItems()]
        paths = [p for p in paths if p]
        if not paths:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(p) for p in paths])
        drag = QDrag(self)
        drag.setMimeData(mime)
        item = self.selectedItems()[0]
        if not item.icon().isNull():
            drag.setPixmap(item.icon().pixmap(72, 72))
        drag.exec(Qt.CopyAction)

    # -- 外部から受け取る
    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e) -> None:
        if not e.mimeData().hasUrls():
            return super().dropEvent(e)
        files = [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
        if files:
            self.dropped.emit(files)
        e.acceptProposedAction()


# --------------------------------------------------------------------------
# 再現パックのプレビュー
# --------------------------------------------------------------------------


class PackDialog(QDialog):
    def __init__(self, text: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("新チャット再現パック")
        self.resize(720, 620)
        lay = QVBoxLayout(self)
        info = QLabel(
            f"{text.count('──') // 1} 個の見出しを含む前提文です。"
            "コピーして新しいチャットの1通目に貼ってください。"
        )
        info.setWordWrap(True)
        self.edit = QTextEdit()
        self.edit.setPlainText(text)
        self.edit.setAcceptRichText(False)
        lay.addWidget(info)
        lay.addWidget(self.edit, 1)

        box = QDialogButtonBox()
        copy = box.addButton("クリップボードへコピー", QDialogButtonBox.AcceptRole)
        copy.setObjectName("copy")
        box.addButton("閉じる", QDialogButtonBox.RejectRole)
        copy.clicked.connect(self.copy_out)
        box.rejected.connect(self.reject)
        lay.addWidget(box)

    def copy_out(self) -> None:
        QGuiApplication.clipboard().setText(self.edit.toPlainText())
        self.accept()


# --------------------------------------------------------------------------
# メインのライブラリウィンドウ
# --------------------------------------------------------------------------


class LibraryWindow(QMainWindow):
    def __init__(self, library: Library, parent=None) -> None:
        super().__init__(parent)
        self.lib = library
        self.lib.load()
        self.current: Note | None = None
        self._loading = False
        self._thumbs: dict = {}

        self.setWindowTitle("ライブラリ")
        self.resize(1180, 760)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(8)

        outer.addLayout(self.build_toolbar())

        split = QSplitter(Qt.Horizontal)
        split.addWidget(self.build_filters())
        split.addWidget(self.build_list())
        split.addWidget(self.build_editor())
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 2)
        split.setStretchFactor(2, 3)
        split.setChildrenCollapsible(False)
        for i, w in enumerate((split.widget(0), split.widget(1), split.widget(2))):
            w.setMinimumWidth((150, 180, 300)[i])
        split.setSizes([210, 380, 560])
        outer.addWidget(split, 1)

        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save_current)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.search.setFocus)

        self.refresh()

    # -- build ---------------------------------------------------------
    def build_toolbar(self) -> QHBoxLayout:
        bar = QHBoxLayout()
        bar.setSpacing(6)

        self.search = QLineEdit()
        self.search.setPlaceholderText("検索（スペース区切りでAND / タイトル・本文・タグ）")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.refresh)
        bar.addWidget(self.search, 1)

        new_btn = QPushButton("＋ 新規", objectName="primary")
        menu = QMenu(new_btn)
        for key, label in KINDS.items():
            act = QAction(label, menu)
            act.triggered.connect(lambda _=False, k=key: self.create(k))
            menu.addAction(act)
        new_btn.setMenu(menu)
        bar.addWidget(new_btn)

        pack = QPushButton("再現パック生成")
        pack.setToolTip("チェックしたメモを1本の前提文にまとめます")
        pack.clicked.connect(self.make_pack)
        bar.addWidget(pack)
        return bar

    def build_filters(self) -> QWidget:
        w = QFrame(objectName="pane")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.setSpacing(6)

        lay.addWidget(QLabel("種別", objectName="paneHead"))
        self.kind_list = QListWidget()
        self.kind_list.setMaximumHeight(230)
        for key, label in KINDS.items():
            it = QListWidgetItem(label)
            it.setData(Qt.UserRole, key)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.kind_list.addItem(it)
        self.kind_list.itemChanged.connect(self.refresh)
        lay.addWidget(self.kind_list)

        lay.addWidget(QLabel("タグ", objectName="paneHead"))
        self.tag_list = QListWidget()
        self.tag_list.itemChanged.connect(self.refresh)
        lay.addWidget(self.tag_list, 1)

        lay.addWidget(QLabel("ステータス", objectName="paneHead"))
        self.status_filter = QComboBox()
        self.status_filter.addItem("すべて", None)
        for key, label in STATUSES.items():
            self.status_filter.addItem(label, key)
        self.status_filter.currentIndexChanged.connect(self.refresh)
        lay.addWidget(self.status_filter)

        clear = QPushButton("絞り込み解除", objectName="ghost")
        clear.clicked.connect(self.clear_filters)
        lay.addWidget(clear)
        return w

    def build_list(self) -> QWidget:
        w = QFrame(objectName="pane")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        self.count_label = QLabel("", objectName="paneHead")
        lay.addWidget(self.count_label)

        self.list = QListWidget()
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self.on_select)
        lay.addWidget(self.list, 1)

        self.empty = QLabel("", objectName="empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.hide()
        lay.addWidget(self.empty)

        row = QHBoxLayout()
        self.check_all = QPushButton("全チェック", objectName="ghost")
        self.check_all.clicked.connect(lambda: self.set_all_checks(True))
        uncheck = QPushButton("全解除", objectName="ghost")
        uncheck.clicked.connect(lambda: self.set_all_checks(False))
        row.addWidget(self.check_all)
        row.addWidget(uncheck)
        row.addStretch(1)
        lay.addLayout(row)
        return w

    def build_editor(self) -> QWidget:
        w = QFrame(objectName="pane")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("タイトル")
        self.title_edit.setObjectName("titleEdit")
        lay.addWidget(self.title_edit)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.kind_box = QComboBox()
        for key, label in KINDS.items():
            self.kind_box.addItem(label, key)
        self.status_box = QComboBox()
        for key, label in STATUSES.items():
            self.status_box.addItem(label, key)
        self.pin_box = QCheckBox("固定")
        meta.addWidget(self.kind_box)
        meta.addWidget(self.status_box)
        meta.addWidget(self.pin_box)
        meta.addStretch(1)
        lay.addLayout(meta)

        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText("タグ（カンマ区切り）  例: セレナ, 画像生成, AI研究室")
        self.tags_edit.setMinimumWidth(0)
        lay.addWidget(self.tags_edit)

        self.body_edit = QTextEdit()
        self.body_edit.setAcceptRichText(False)
        self.body_edit.setPlaceholderText("本文")
        self.body_edit.setMinimumWidth(0)
        lay.addWidget(self.body_edit, 1)

        att_head = QHBoxLayout()
        att_label = ElidedLabel("添付（イラスト・参考ファイル）", objectName="paneHead")
        att_head.addWidget(att_label, 1)
        self.att_add = QPushButton("＋", objectName="ghost")
        self.att_add.setToolTip("ファイルを添付する")
        self.att_add.clicked.connect(self.attach_dialog)
        self.att_icon = QPushButton("★", objectName="ghost")
        self.att_icon.setToolTip("選んだイラストを一覧のアイコンにする（もう一度押すと解除）")
        self.att_icon.clicked.connect(self.set_icon)
        self.att_open = QPushButton("開く", objectName="ghost")
        self.att_open.clicked.connect(self.open_attachment)
        self.att_copy = QPushButton("コピー", objectName="ghost")
        self.att_copy.setToolTip("選んだファイルをクリップボードへ（画像は画像として）")
        self.att_copy.clicked.connect(self.copy_attachment)
        self.att_del = QPushButton("外す", objectName="ghost")
        self.att_del.clicked.connect(self.detach_attachment)
        for b in (self.att_add, self.att_icon, self.att_open, self.att_copy, self.att_del):
            att_head.addWidget(b)
        lay.addLayout(att_head)

        self.attachments = AttachmentView()
        self.attachments.dropped.connect(self.attach_files)
        self.attachments.itemDoubleClicked.connect(lambda _: self.open_attachment())
        lay.addWidget(self.attachments)

        link_head = QHBoxLayout()
        link_head.addWidget(ElidedLabel("リンク（参照のみ・コピーしない）", objectName="paneHead"), 1)
        self.link_folder = QPushButton("＋📁", objectName="ghost")
        self.link_folder.setToolTip("画像フォルダなどを参照先として登録する")
        self.link_folder.clicked.connect(self.add_link_folder)
        self.link_file = QPushButton("＋📄", objectName="ghost")
        self.link_file.setToolTip("ファイルを参照先として登録する")
        self.link_file.clicked.connect(self.add_link_file)
        self.link_open = QPushButton("開く", objectName="ghost")
        self.link_open.setToolTip("エクスプローラーで開く")
        self.link_open.clicked.connect(self.open_link)
        self.link_copy = QPushButton("パス", objectName="ghost")
        self.link_copy.setToolTip("パスをクリップボードにコピー")
        self.link_copy.clicked.connect(self.copy_link)
        self.link_del = QPushButton("外す", objectName="ghost")
        self.link_del.clicked.connect(self.remove_link)
        for b in (self.link_folder, self.link_file, self.link_open,
                  self.link_copy, self.link_del):
            link_head.addWidget(b)
        lay.addLayout(link_head)

        self.links = QListWidget()
        self.links.setFixedHeight(74)
        self.links.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.links.setToolTip("ダブルクリックで開く")
        self.links.itemDoubleClicked.connect(lambda _: self.open_link())
        lay.addWidget(self.links)

        row = QHBoxLayout()
        self.hint = ElidedLabel("", objectName="rowSub")
        self.save_btn = QPushButton("保存", objectName="primary")
        self.save_btn.clicked.connect(self.save_current)
        self.copy_btn = QPushButton("本文コピー", objectName="copy")
        self.copy_btn.clicked.connect(lambda: self.copy_note(self.current))
        self.tpl_btn = QPushButton("テンプレ", objectName="ghost")
        self.tpl_btn.setToolTip("空のときだけ、種別に応じたテンプレを入れます")
        self.tpl_btn.clicked.connect(self.insert_template)
        self.del_btn = QPushButton("削除", objectName="ghost")
        self.del_btn.clicked.connect(self.delete_current)
        row.addWidget(self.hint, 1)
        row.addWidget(self.tpl_btn)
        row.addWidget(self.copy_btn)
        row.addWidget(self.save_btn)
        row.addWidget(self.del_btn)
        lay.addLayout(row)

        self.set_editor_enabled(False)
        return w

    # -- filters -------------------------------------------------------
    def checked(self, widget: QListWidget) -> set[str]:
        out = set()
        for i in range(widget.count()):
            it = widget.item(i)
            if it.checkState() == Qt.Checked:
                out.add(it.data(Qt.UserRole) or it.text())
        return out

    def clear_filters(self) -> None:
        self._loading = True
        for lw in (self.kind_list, self.tag_list):
            for i in range(lw.count()):
                lw.item(i).setCheckState(Qt.Unchecked)
        self.status_filter.setCurrentIndex(0)
        self.search.clear()
        self._loading = False
        self.refresh()

    def sync_tags(self) -> None:
        keep = self.checked(self.tag_list)
        self._loading = True
        self.tag_list.clear()
        for tag in self.lib.all_tags():
            it = QListWidgetItem(f"#{tag}")
            it.setData(Qt.UserRole, tag)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if tag in keep else Qt.Unchecked)
            self.tag_list.addItem(it)
        self._loading = False

    # -- list ----------------------------------------------------------
    def refresh(self) -> None:
        if self._loading:
            return
        self.sync_tags()
        keep_checked = getattr(self, "_checked_ids", set())
        keep_id = self.current.id if self.current else None

        notes = self.lib.filter(
            query=self.search.text().strip(),
            kinds=self.checked(self.kind_list) or None,
            tags=self.checked(self.tag_list) or None,
            status=self.status_filter.currentData(),
        )
        self.list.blockSignals(True)
        self.list.clear()
        for n in notes:
            item = QListWidgetItem()
            row = NoteRow(n, self.thumb_for(n))
            row.check.setChecked(n.id in keep_checked)
            row.check.stateChanged.connect(self.remember_checks)
            row.copied.connect(self.copy_note)
            row.pinned.connect(self.toggle_pin)
            # 幅は主張させない。主張するとペインが縮まなくなる。
            item.setSizeHint(QSize(0, row.sizeHint().height()))
            item.setData(Qt.UserRole, n.id)
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
            if n.id == keep_id:
                self.list.setCurrentItem(item)
        self.list.blockSignals(False)
        self.count_label.setText(f"{len(notes)} 件 / 全 {len(self.lib.notes)} 件")

        if not notes:
            self.empty.setText(
                "まだメモがありません。\n「＋ 新規」からテンプレを選んで始めてください。"
                if not self.lib.notes
                else "絞り込みに一致するメモがありません。\n「絞り込み解除」で全件に戻せます。"
            )
            self.empty.show()
            self.list.hide()
            self.current = None
            self.set_editor_enabled(False)
        else:
            self.empty.hide()
            self.list.show()

    def thumb_for(self, note: Note) -> QPixmap | None:
        """一覧用の正方形サムネ。更新時刻をキーにキャッシュする。"""
        path = self.lib.first_image(note)
        if not path:
            return None
        key = (note.id, note.updated, path.name)
        hit = self._thumbs.get(key)
        if hit is not None:
            return hit
        pm = QPixmap(str(path))
        if pm.isNull():
            return None
        side = min(pm.width(), pm.height())
        # 中央を正方形に切り出してから縮小（顔が潰れないように）
        pm = pm.copy((pm.width() - side) // 2, 0, side, side)
        pm = pm.scaled(NoteRow.THUMB * 2, NoteRow.THUMB * 2,
                       Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self._thumbs = {key: pm} if len(self._thumbs) > 200 else self._thumbs
        self._thumbs[key] = pm
        return pm

    def rows(self):
        for i in range(self.list.count()):
            w = self.list.itemWidget(self.list.item(i))
            if w:
                yield w

    def remember_checks(self) -> None:
        self._checked_ids = {r.note.id for r in self.rows() if r.check.isChecked()}

    def set_all_checks(self, on: bool) -> None:
        for r in self.rows():
            r.check.setChecked(on)
        self.remember_checks()

    # -- editing -------------------------------------------------------
    def set_editor_enabled(self, on: bool) -> None:
        for w in (self.title_edit, self.kind_box, self.status_box, self.pin_box,
                  self.tags_edit, self.body_edit):
            w.setEnabled(on)
        for b in (self.save_btn, self.copy_btn, self.tpl_btn, self.del_btn,
                  self.att_add, self.att_icon, self.att_open, self.att_copy, self.att_del,
                  self.link_folder, self.link_file, self.link_open,
                  self.link_copy, self.link_del):
            b.setEnabled(on)
        self.attachments.setEnabled(on)
        self.links.setEnabled(on)
        if not on:
            self.attachments.clear()
            self.links.clear()
            self.hint.setText("メモを選ぶか「＋ 新規」で作成してください")
            self.title_edit.clear()
            self.tags_edit.clear()
            self.body_edit.clear()

    def on_select(self, item: QListWidgetItem | None, _prev=None) -> None:
        self.save_current(silent=True)
        if item is None:
            self.current = None
            self.set_editor_enabled(False)
            return
        note_id = item.data(Qt.UserRole)
        self.current = next((n for n in self.lib.notes if n.id == note_id), None)
        if not self.current:
            return
        self._loading = True
        self.title_edit.setText(self.current.title)
        self.kind_box.setCurrentIndex(self.kind_box.findData(self.current.kind))
        self.status_box.setCurrentIndex(self.status_box.findData(self.current.status))
        self.pin_box.setChecked(self.current.pinned)
        self.tags_edit.setText(", ".join(self.current.tags))
        self.body_edit.setPlainText(self.current.body)
        self._loading = False
        self.set_editor_enabled(True)
        self.show_attachments()
        self.show_links()
        self.hint.setText(f"更新 {self.current.updated[:16].replace('T', ' ')}")

    def pull_editor(self) -> bool:
        """編集内容をNoteへ反映。変更があればTrue。"""
        if not self.current:
            return False
        n = self.current
        tags = [t.strip().lstrip("#") for t in self.tags_edit.text().split(",")]
        tags = [t for t in tags if t]
        before = (n.title, n.kind, n.status, n.pinned, n.tags, n.body)
        n.title = self.title_edit.text().strip() or "無題"
        n.kind = self.kind_box.currentData()
        n.status = self.status_box.currentData()
        n.pinned = self.pin_box.isChecked()
        n.tags = tags
        n.body = self.body_edit.toPlainText()
        return before != (n.title, n.kind, n.status, n.pinned, n.tags, n.body)

    def save_current(self, silent: bool = False) -> None:
        if not self.current or self._loading:
            return
        if not self.pull_editor():
            return
        self.lib.save(self.current)
        if not silent:
            self.hint.setText("保存しました")
        self.refresh()

    def create(self, kind: str) -> None:
        self.save_current(silent=True)
        note = self.lib.new(kind)
        self.lib.save(note)
        # ここで self.current を新ノートにしてはいけない。
        # 直後の select_by_id → on_select が「切替前の保存」を走らせ、
        # 前のノートの編集内容を新ノートへ書き込んでしまうため。
        self.current = None
        # 絞り込みが効いていると新しいメモが一覧に出ず、
        # 「新規を押したのに何も起きない」ように見えるので必ず解除する。
        self.clear_filters()
        self.select_by_id(note.id)
        self.title_edit.setFocus()
        self.title_edit.selectAll()

    def select_by_id(self, note_id: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.UserRole) == note_id:
                self.list.setCurrentRow(i)
                return

    def insert_template(self) -> None:
        if not self.current:
            return
        if self.body_edit.toPlainText().strip():
            QMessageBox.information(self, "ライブラリ", "本文が空のときだけ挿入できます。")
            return
        self.body_edit.setPlainText(TEMPLATES.get(self.kind_box.currentData(), ""))

    def delete_current(self) -> None:
        if not self.current:
            return
        ok = QMessageBox.question(
            self, "ライブラリ", f"「{self.current.title}」を削除しますか？"
        )
        if ok != QMessageBox.Yes:
            return
        self.lib.delete(self.current)
        self.current = None
        self.set_editor_enabled(False)
        self.body_edit.clear()
        self.title_edit.clear()
        self.refresh()

    def toggle_pin(self, note: Note) -> None:
        note.pinned = not note.pinned
        self.lib.save(note)
        self.refresh()

    def copy_note(self, note: Note | None) -> None:
        if not note:
            return
        if note is self.current:
            self.pull_editor()
        QGuiApplication.clipboard().setText(note.body)
        self.hint.setText("本文をコピーしました")

    # -- 添付 -----------------------------------------------------------
    def show_attachments(self) -> None:
        self.attachments.clear()
        if not self.current:
            return
        icon_name = self.current.icon or (
            self.lib.first_image(self.current).name
            if self.lib.first_image(self.current) else ""
        )
        for name in self.current.files:
            path = self.lib.file_path(self.current, name)
            item = QListWidgetItem(name)
            item.setData(Qt.UserRole, str(path.resolve()))
            item.setData(Qt.UserRole + 1, name)
            is_icon = name == icon_name
            item.setToolTip(name + ("（一覧アイコン）" if is_icon else ""))
            if path.suffix.lower() in IMAGE_EXT:
                pm = QPixmap(str(path))
                if not pm.isNull():
                    item.setIcon(QIcon(pm))
            label = name if not item.icon().isNull() else (
                f"[{path.suffix.lstrip('.').upper() or '?'}]\n{name}"
            )
            item.setText(("★ " if is_icon else "") + label)
            self.attachments.addItem(item)

    def attach_dialog(self) -> None:
        if not self.current:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "添付するファイルを選ぶ")
        if paths:
            self.attach_files([Path(p) for p in paths])

    def attach_files(self, files: list) -> None:
        if not self.current:
            return
        self.pull_editor()
        for f in files:
            if Path(f).is_file():
                self.lib.attach(self.current, Path(f))
        self.show_attachments()
        self.refresh()
        self.hint.setText(f"添付 {len(self.current.files)} 件")

    def selected_attachment(self) -> Path | None:
        items = self.attachments.selectedItems()
        if not items:
            self.hint.setText("先に添付を選んでください")
            return None
        return Path(items[0].data(Qt.UserRole))

    def set_icon(self) -> None:
        items = self.attachments.selectedItems()
        if not items or not self.current:
            self.hint.setText("先にイラストを選んでください")
            return
        name = items[0].data(Qt.UserRole + 1)
        self.pull_editor()
        if not self.lib.set_icon(self.current, name):
            self.hint.setText("画像ファイルだけをアイコンにできます")
            return
        self._thumbs.clear()
        self.show_attachments()
        self.refresh()
        self.hint.setText(
            f"アイコンを {self.current.icon} にしました" if self.current.icon
            else "アイコン指定を解除しました"
        )

    def open_attachment(self) -> None:
        p = self.selected_attachment()
        if p and p.exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def copy_attachment(self) -> None:
        p = self.selected_attachment()
        if not p or not p.exists():
            return
        cb = QGuiApplication.clipboard()
        if p.suffix.lower() in IMAGE_EXT:
            pm = QPixmap(str(p))
            if not pm.isNull():
                cb.setImage(pm.toImage())
                self.hint.setText("画像をコピーしました")
                return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p))])
        mime.setText(p.name)
        cb.setMimeData(mime)
        self.hint.setText("ファイルをコピーしました")

    def detach_attachment(self) -> None:
        p = self.selected_attachment()
        if not p or not self.current:
            return
        ok = QMessageBox.question(self, "添付", f"「{p.name}」を外しますか？")
        if ok != QMessageBox.Yes:
            return
        self.lib.detach(self.current, p.name)
        self.show_attachments()
        self.refresh()

    def add_from_file(self, src, kind: str = "ask_later", body: str = "") -> Note:
        """トレイの画像/ファイルスロットから、添付付きのメモを作る。"""
        src = Path(src)
        self.save_current(silent=True)
        stem = src.stem
        # トレイの画像は <内部ID>.png という名前なので、そのままでは探せない
        if re.fullmatch(r"[0-9a-f]{8,12}", stem):
            stem = "画像 " + dt.datetime.now().strftime("%m-%d %H:%M")
        note = Note(kind=kind, title=stem[:40] or "無題", body=body)
        self.lib.save(note)
        self.lib.attach(note, src)
        self.current = None
        self.clear_filters()
        self.select_by_id(note.id)
        self.show()
        self.raise_()
        self.activateWindow()
        return note

    # -- リンク ---------------------------------------------------------
    def show_links(self) -> None:
        self.links.clear()
        if not self.current:
            return
        for target in self.current.links:
            p = Path(target)
            exists = p.exists()
            kind = "📁" if p.is_dir() else "📄"
            item = QListWidgetItem(f"{kind if exists else '⚠'} {target}")
            item.setData(Qt.UserRole, target)
            item.setToolTip(target if exists else f"見つかりません: {target}")
            if not exists:
                item.setForeground(Qt.gray)
            self.links.addItem(item)

    def _add_link(self, target: str) -> None:
        if not target:
            return
        self.pull_editor()
        if not self.lib.add_link(self.current, target):
            self.hint.setText("すでに登録されています")
            return
        self.show_links()
        self.refresh()
        self.hint.setText(f"リンクを追加: {Path(target).name}")

    def add_link_folder(self) -> None:
        if not self.current:
            return
        d = QFileDialog.getExistingDirectory(self, "参照するフォルダを選ぶ")
        self._add_link(d)

    def add_link_file(self) -> None:
        if not self.current:
            return
        f, _ = QFileDialog.getOpenFileName(self, "参照するファイルを選ぶ")
        self._add_link(f)

    def selected_link(self) -> str | None:
        items = self.links.selectedItems()
        if not items:
            self.hint.setText("先にリンクを選んでください")
            return None
        return items[0].data(Qt.UserRole)

    def open_link(self) -> None:
        target = self.selected_link()
        if not target:
            return
        p = Path(target)
        if not p.exists():
            self.hint.setText(f"見つかりません: {target}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def copy_link(self) -> None:
        target = self.selected_link()
        if target:
            QGuiApplication.clipboard().setText(target)
            self.hint.setText("パスをコピーしました")

    def remove_link(self) -> None:
        target = self.selected_link()
        if not target or not self.current:
            return
        self.pull_editor()
        self.lib.remove_link(self.current, target)
        self.show_links()
        self.refresh()
        self.hint.setText("リンクを外しました（実体は消していません）")

    # -- pack ----------------------------------------------------------
    def make_pack(self) -> None:
        self.save_current(silent=True)
        chosen = [r.note for r in self.rows() if r.check.isChecked()]
        if not chosen:
            QMessageBox.information(
                self, "再現パック",
                "一覧の左側にあるチェックで、パックに含めるメモを選んでください。",
            )
            return
        header = PACK_TEMPLATE if False else ""
        text = build_pack(chosen, header=header)
        PackDialog(text, self).exec()

    # -- 外部から --------------------------------------------------------
    def add_from_text(self, body: str, kind: str = "ask_later") -> Note:
        """トレイのスロットからメモを昇格させる。"""
        title = next((l.strip() for l in body.splitlines() if l.strip()), "無題")
        note = Note(kind=kind, title=title[:40], body=body)
        self.lib.save(note)
        self.refresh()
        self.select_by_id(note.id)
        self.show()
        self.raise_()
        self.activateWindow()
        return note

    def closeEvent(self, e) -> None:
        self.save_current(silent=True)
        super().closeEvent(e)
