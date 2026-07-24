"""
library.py — AI作業用コンテキストの永続ライブラリ（Qt非依存）

1メモ = 1つの Markdown ファイル。
    <HOME>/library/<slug>-<id>.md

先頭にフロントマターでメタデータを持つ:

    ---
    id: 7f3a91c2
    kind: codex_spec
    title: AVAX ToD Gacha SHORT v1
    tags: [Codex, bot_lab, ToD]
    pinned: true
    status: open
    created: 2026-07-10T13:40:00+09:00
    updated: 2026-07-10T14:02:00+09:00
    ---
    【目的】
    ...

この形式にする理由:
  - Codex にファイルをそのまま渡せる
  - git の差分が人間に読める
  - ripgrep でアプリ外から検索できる
  - アプリが壊れてもメモは生き残る
"""

from __future__ import annotations

import datetime as dt
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

# --------------------------------------------------------------------------
# 種別
# --------------------------------------------------------------------------

KINDS: dict[str, str] = {
    "context": "前提",
    "decision": "決定事項",
    "ask_later": "あとで聞く",
    "claude_spec": "Claude指示書",
    "codex_spec": "Codex指示書",
    "image_prompt": "画像プロンプト",
    "character": "キャラ設定",
}

# 再現パックに載せる順序（前提 → 決定 → 素材 → 質問）
PACK_ORDER = [
    "context",
    "decision",
    "character",
    "image_prompt",
    "claude_spec",
    "codex_spec",
    "ask_later",
]

STATUSES: dict[str, str] = {"open": "未処理", "done": "完了"}

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp"}


# --------------------------------------------------------------------------
# テンプレート
# --------------------------------------------------------------------------

TEMPLATES: dict[str, str] = {
    "claude_spec": """【目的】


【現状】


【やりたいこと】


【制約】


【触っていい範囲】


【触ってほしくない範囲】


【期待する出力】


【注意点】
既存機能を壊さないこと。
変更前に影響範囲を確認すること。
""",
    "codex_spec": """【目的】


【現状】


【やりたいこと】


【触っていいファイル】


【触ってほしくないファイル】


【制約】


【期待する出力】


【テスト方法】


【注意点】
""",
    "image_prompt": """【キャラ固定情報】


【今回の衣装】


【表情】


【ポーズ】


【背景】


【雰囲気】


【構図】


【画風】


【必ず守ること】


【NG要素】
""",
    "character": """【キャラ名】


【英字ID】


【一人称】


【ユーザーの呼び方】


【性格】


【口調】


【雰囲気】


【好きなもの】


【苦手なもの】


【見た目】


【服装】


【話し方の例】


【画像生成用プロンプト】


【NG要素】


【新チャット用まとめ】
""",
    "context": """【プロジェクト名】


【現在の目的】


【前提】
""",
    "decision": """【決めたこと】


【理由】


【却下した案】
""",
    "ask_later": """【聞きたいこと】


【背景】
""",
}

PACK_TEMPLATE = """【プロジェクト名】


【現在の目的】


【これまでに決まったこと】


【使うキャラ・設定】


【今回やりたいこと】


【参照すべきプロンプト】


【出力してほしいもの】


【注意点】
"""


# --------------------------------------------------------------------------
# フロントマター（最小限の自前パーサ。PyYAML には依存しない）
# --------------------------------------------------------------------------

FM = "---"


def _dump_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(str(x) for x in v) + "]"
    return str(v)


def _load_value(s: str):
    s = s.strip()
    if s in ("true", "false"):
        return s == "true"
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [x.strip().strip("'\"") for x in inner.split(",") if x.strip()]
    return s.strip("'\"")


def parse_frontmatter(text: str) -> tuple[dict, str]:
    r"""(メタデータ, 本文) を返す。フロントマターが無ければ ({}, 全文)。

    値は1行形式 `key: [a, b]` と、複数行形式
        key:
          - C:\path\with, comma
    の両方を受け付ける。後者はカンマを含むパスのために必要。
    """
    if not text.startswith(FM):
        return {}, text
    end = text.find(f"\n{FM}", len(FM))
    if end == -1:
        return {}, text
    head = text[len(FM) : end]
    body = text[end + len(FM) + 1 :]

    meta: dict = {}
    key = None
    for raw_line in head.splitlines():
        if not raw_line.strip():
            continue
        # 複数行リストの要素
        if raw_line.startswith((" ", "\t")) and raw_line.strip().startswith("- "):
            if key is not None:
                meta.setdefault(key, [])
                if isinstance(meta[key], list):
                    meta[key].append(raw_line.strip()[2:].strip())
            continue
        line = raw_line.strip()
        if ":" not in line:
            continue
        key, _, rest = line.partition(":")
        key = key.strip()
        meta[key] = [] if not rest.strip() else _load_value(rest)
    return meta, body.lstrip("\n")


def dump_frontmatter(meta: dict, body: str) -> str:
    lines = [FM]
    for k, v in meta.items():
        # カンマや角括弧を含むリストは1行形式では復元できない
        if isinstance(v, list) and any(("," in str(x) or "]" in str(x)) for x in v):
            lines.append(f"{k}:")
            lines.extend(f"  - {x}" for x in v)
        else:
            lines.append(f"{k}: {_dump_value(v)}")
    lines.append(FM)
    return "\n".join(lines) + "\n" + body.rstrip("\n") + "\n"


# --------------------------------------------------------------------------
# ノート
# --------------------------------------------------------------------------

_SLUG_BAD = re.compile(r'[\\/:*?"<>|\s]+')


def now_iso() -> str:
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def slugify(title: str) -> str:
    s = _SLUG_BAD.sub("_", title.strip())
    s = s.strip("_")[:40]
    return s or "untitled"


@dataclass
class Note:
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    kind: str = "ask_later"
    title: str = "無題"
    tags: list[str] = field(default_factory=list)
    pinned: bool = False
    status: str = "open"
    created: str = field(default_factory=now_iso)
    updated: str = field(default_factory=now_iso)
    body: str = ""
    files: list[str] = field(default_factory=list)   # 添付ファイル名
    icon: str = ""                                   # 一覧アイコンに使う添付名
    links: list[str] = field(default_factory=list)   # 外部フォルダ/ファイルへの参照

    # 実ファイルの位置（読み込み時に設定）
    path: Path | None = field(default=None, repr=False, compare=False)

    @property
    def kind_label(self) -> str:
        return KINDS.get(self.kind, self.kind)

    @property
    def status_label(self) -> str:
        return STATUSES.get(self.status, self.status)

    def filename(self) -> str:
        return f"{slugify(self.title)}-{self.id}.md"

    def to_text(self) -> str:
        meta = {
            "id": self.id,
            "kind": self.kind,
            "title": self.title,
            "tags": self.tags,
            "pinned": self.pinned,
            "status": self.status,
            "created": self.created,
            "updated": self.updated,
            "files": self.files,
            "icon": self.icon,
            "links": self.links,
        }
        return dump_frontmatter(meta, self.body)

    @staticmethod
    def from_text(text: str, path: Path | None = None) -> "Note":
        meta, body = parse_frontmatter(text)
        n = Note(
            id=str(meta.get("id") or uuid.uuid4().hex[:8]),
            kind=str(meta.get("kind") or "ask_later"),
            title=str(meta.get("title") or "無題"),
            tags=list(meta.get("tags") or []),
            pinned=bool(meta.get("pinned") or False),
            status=str(meta.get("status") or "open"),
            created=str(meta.get("created") or now_iso()),
            updated=str(meta.get("updated") or now_iso()),
            body=body,
            files=list(meta.get("files") or []),
            icon=str(meta.get("icon") or ""),
            links=list(meta.get("links") or []),
        )
        n.path = path
        return n

    def matches(self, query: str) -> bool:
        if not query:
            return True
        q = query.lower()
        hay = " ".join(
            [self.title, self.body, " ".join(self.tags), " ".join(self.links)]
        ).lower()
        return all(term in hay for term in q.split())

    def sort_key(self) -> tuple:
        return (0 if self.pinned else 1, _neg_time(self.updated), self.title)


def _neg_time(iso: str) -> str:
    """新しい順に並べるための降順キー（文字列比較で使う）。"""
    return "".join(chr(0x10FFFF - ord(c)) if ord(c) < 0x10FFFF else c for c in iso)


# --------------------------------------------------------------------------
# ライブラリ
# --------------------------------------------------------------------------


class Library:
    def __init__(self, home: Path | None = None) -> None:
        base = home or Path(
            os.environ.get("PASTE_TRAY_HOME", Path.home() / ".paste_tray")
        )
        self.dir = Path(base) / "library"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.notes: list[Note] = []

    # -- io ------------------------------------------------------------
    def load(self) -> list[Note]:
        self.notes = []
        for p in sorted(self.dir.glob("*.md")):
            try:
                self.notes.append(Note.from_text(p.read_text(encoding="utf-8"), p))
            except (OSError, UnicodeDecodeError):
                continue
        self.sort()
        return self.notes

    def sort(self) -> None:
        self.notes.sort(key=Note.sort_key)

    def save(self, note: Note) -> Path:
        """本文を書き出す。タイトル変更でファイル名が変わる場合は旧ファイルを消す。"""
        note.updated = now_iso()
        target = self.dir / note.filename()
        old = note.path
        tmp = target.with_suffix(".tmp")
        tmp.write_text(note.to_text(), encoding="utf-8", newline="\n")
        tmp.replace(target)
        note.path = target
        if old and old.exists() and old.resolve() != target.resolve():
            try:
                old.unlink()
            except OSError:
                pass
        if note not in self.notes:
            self.notes.append(note)
        self.sort()
        return target

    def delete(self, note: Note) -> None:
        if note.path and note.path.exists():
            try:
                note.path.unlink()
            except OSError:
                pass
        shutil.rmtree(self.files_dir(note), ignore_errors=True)
        self.notes = [n for n in self.notes if n.id != note.id]

    # -- 添付 -----------------------------------------------------------
    def files_dir(self, note: Note) -> Path:
        """添付の置き場。タイトルではなくIDで紐づけるので改名に強い。"""
        return self.dir / "_assets" / note.id

    def file_path(self, note: Note, name: str) -> Path:
        return self.files_dir(note) / name

    def attach(self, note: Note, src: Path) -> str:
        """ファイルをメモに添付し、保存後のファイル名を返す。"""
        d = self.files_dir(note)
        d.mkdir(parents=True, exist_ok=True)
        # フロントマターは [a, b] 形式なのでカンマは使えない
        safe = _SLUG_BAD.sub("_", src.name).replace(",", "_")
        target = d / safe
        stem, suf = target.stem, target.suffix
        i = 2
        while target.exists():
            target = d / f"{stem}_{i}{suf}"
            i += 1
        shutil.copyfile(src, target)
        if target.name not in note.files:
            note.files.append(target.name)
        self.save(note)
        return target.name

    def detach(self, note: Note, name: str) -> None:
        p = self.file_path(note, name)
        if p.exists():
            try:
                p.unlink()
            except OSError:
                pass
        note.files = [f for f in note.files if f != name]
        if note.icon == name:
            note.icon = ""
        self.save(note)

    def set_icon(self, note: Note, name: str) -> bool:
        """添付のひとつを一覧アイコンに指定する。画像でなければ何もしない。"""
        p = self.file_path(note, name)
        if name not in note.files or p.suffix.lower() not in IMAGE_SUFFIXES:
            return False
        note.icon = "" if note.icon == name else name   # 再指定で解除
        self.save(note)
        return True

    # -- リンク（コピーせず参照するだけ） -----------------------------------
    def add_link(self, note: Note, target: str | Path) -> bool:
        t = str(Path(target))
        if t in note.links:
            return False
        note.links.append(t)
        self.save(note)
        return True

    def remove_link(self, note: Note, target: str) -> None:
        note.links = [x for x in note.links if x != target]
        self.save(note)

    def first_image(self, note: Note) -> Path | None:
        """一覧のサムネイル。明示指定があればそれ、無ければ最初の画像添付。"""
        if note.icon:
            p = self.file_path(note, note.icon)
            if p.exists() and p.suffix.lower() in IMAGE_SUFFIXES:
                return p
        for name in note.files:
            p = self.file_path(note, name)
            if p.suffix.lower() in IMAGE_SUFFIXES and p.exists():
                return p
        return None

    # -- query ---------------------------------------------------------
    def all_tags(self) -> list[str]:
        tags = {t for n in self.notes for t in n.tags}
        return sorted(tags)

    def filter(
        self,
        query: str = "",
        kinds: set[str] | None = None,
        tags: set[str] | None = None,
        status: str | None = None,
    ) -> list[Note]:
        out = []
        for n in self.notes:
            if kinds and n.kind not in kinds:
                continue
            if tags and not tags.issubset(set(n.tags)):
                continue
            if status and n.status != status:
                continue
            if not n.matches(query):
                continue
            out.append(n)
        return out

    def new(self, kind: str = "ask_later", title: str = "", body: str = "") -> Note:
        return Note(
            kind=kind,
            title=title or f"新しい{KINDS.get(kind, kind)}",
            body=body if body else TEMPLATES.get(kind, ""),
        )


# --------------------------------------------------------------------------
# 新チャット再現パック
# --------------------------------------------------------------------------


def build_pack(notes: list[Note], header: str = "") -> str:
    """選んだメモを、新しいチャットに貼れる1本のテキストへまとめる。"""
    if not notes:
        return ""
    chunks: list[str] = []
    if header.strip():
        chunks.append(header.strip())

    ordered = sorted(
        notes,
        key=lambda n: (
            PACK_ORDER.index(n.kind) if n.kind in PACK_ORDER else len(PACK_ORDER),
            n.title,
        ),
    )
    current = None
    for n in ordered:
        if n.kind != current:
            current = n.kind
            chunks.append(f"\n■ {n.kind_label}")
        body = n.body.strip()
        head = f"\n── {n.title} ──"
        if n.files:
            head += "\n（添付: " + ", ".join(n.files) + "）"
        chunks.append(f"{head}\n{body}")

    chunks.append(
        "\n──\n以上が前提です。把握したうえで、"
        "【今回やりたいこと】に答えてください。"
    )
    return "\n".join(chunks).strip() + "\n"
