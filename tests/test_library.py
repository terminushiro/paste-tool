from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from library import Library, Note, slugify


class LibraryTests(unittest.TestCase):
    def test_slugify_removes_windows_unsafe_characters(self) -> None:
        self.assertEqual(slugify('  a/b:c*?"<>| d  '), "a_b_c_d")
        self.assertEqual(slugify("   "), "untitled")

    def test_note_round_trip_preserves_metadata_and_body(self) -> None:
        original = Note(
            id="abc12345",
            kind="decision",
            title="公開方針",
            tags=["GitHub", "安全"],
            pinned=True,
            status="done",
            body="個人データを含めない。",
            files=["sample.txt"],
            links=[r"C:\example"],
        )

        restored = Note.from_text(original.to_text())

        self.assertEqual(restored.id, original.id)
        self.assertEqual(restored.kind, original.kind)
        self.assertEqual(restored.title, original.title)
        self.assertEqual(restored.tags, original.tags)
        self.assertTrue(restored.pinned)
        self.assertEqual(restored.status, "done")
        self.assertEqual(restored.body.rstrip("\n"), original.body)
        self.assertEqual(restored.files, original.files)
        self.assertEqual(restored.links, original.links)

    def test_library_save_load_and_filter(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            library = Library(Path(temp_dir))
            first = library.new(
                kind="context",
                title="復元テスト",
                body="安全な保存を確認する",
            )
            first.tags = ["test", "local"]
            path = library.save(first)

            self.assertTrue(path.is_file())
            reloaded = Library(Path(temp_dir))
            notes = reloaded.load()
            self.assertEqual(len(notes), 1)
            self.assertEqual(notes[0].title, "復元テスト")
            self.assertEqual(reloaded.filter(query="安全")[0].id, first.id)
            self.assertEqual(reloaded.filter(tags={"local"})[0].id, first.id)
            self.assertEqual(reloaded.filter(query="存在しない"), [])
