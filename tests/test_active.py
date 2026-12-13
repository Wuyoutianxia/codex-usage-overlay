import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

from active import ActivePage, resolve
from overlay import QApplication, Overlay, view
from usage import Session


class ActiveTest(unittest.TestCase):
    def test_display_name_and_legacy_title(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "sessions"
            db = sqlite3.connect(root.parent / "state_5.sqlite")
            try:
                db.execute("create table threads (id text, name text, title text)")
                ids = [str(uuid4()) for _ in range(4)]
                db.executemany("insert into threads values (?,?,?)",
                               zip(ids, ["新名称", None, "", "另一名称"],
                                   ["原始标题", "旧会话", "旧标题", "新名称"]))
                db.commit()
                for title, tid in zip(["新名称", "旧会话", "旧标题", "另一名称"], ids):
                    self.assertEqual(resolve(root, title, [], [title]), tid)
                reasons = []
                self.assertIsNone(resolve(root, "原始标题", [], ["原始标题"], report=reasons.append))
                self.assertIn("未匹配", reasons[-1])
                db.execute("update threads set name='新名称' where id=?", (ids[-1],))
                db.commit()
                self.assertIsNone(resolve(root, "新名称", [], ["新名称"], report=reasons.append))
                self.assertIn("同名", reasons[-1])
            finally:
                db.close()

    def test_file_panel_does_not_block_switch(self):
        page = ActivePage((1, 2), None)
        page.api = Mock()
        docs = page.api.ElementFromHandle.return_value.FindAll.return_value
        docs.Length = 1
        doc = docs.GetElement.return_value
        doc.CurrentAutomationId = "RootWebArea"
        tab = Mock(CurrentControlType=50019, CurrentName="start.cmd",
                   CurrentAutomationId="app-shell-tab-app-shell-tab:9",
                   CurrentAriaProperties="selected=true")
        button = Mock(CurrentControlType=50000, CurrentAriaProperties="current=page")
        items = doc.FindAll.return_value
        items.Length = 2
        items.GetElement.side_effect = [tab, button] * 4
        with tempfile.TemporaryDirectory() as folder, patch("windows.codex_target", return_value=page.target), \
                patch("windows.minimized", return_value=False):
            page.root = Path(folder) / "sessions"
            db = sqlite3.connect(page.root.parent / "state_5.sqlite")
            try:
                db.execute("create table threads (title text, id text)")
                for title in ("A", "B"):
                    tid = str(uuid4())
                    db.execute("insert into threads values (?, ?)", (title, tid))
                    db.commit()
                    doc.CurrentName = button.CurrentName = title
                    self.assertIsNone(page.poll())
                    self.assertEqual(page.poll(), tid)
            finally:
                db.close()

    def test_unique_index_and_page(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / "sessions"
            tid = str(uuid4())
            db = sqlite3.connect(root.parent / "state_5.sqlite")
            try:
                db.execute("create table threads (title text, id text)")
                db.execute("insert into threads values ('A', ?)", (tid,))
                db.commit()
                self.assertEqual(resolve(root, "A", ["A"], ["A"]), tid)
                self.assertEqual(resolve(root, "A", [], ["A"]), tid)
                self.assertEqual(resolve(root, "A", ["A"], []), tid)
                for tabs, pages in [([], []), (["B"], ["A"]),
                                    (["A"], ["A", "A"]), (["A"], ["B"])]:
                    self.assertIsNone(resolve(root, "A", tabs, pages))
                db.execute("insert into threads values ('A', ?)", (str(uuid4()),))
                db.commit()
                self.assertIsNone(resolve(root, "A", ["A"], ["A"]))
            finally:
                db.close()

    def test_switch_requires_confirmation(self):
        page = ActivePage(None, None)
        with patch.object(page, "read", side_effect=["A", "A", "B", "B", OSError(), "B", "B"]):
            self.assertEqual([page.poll() for _ in range(7)],
                             [None, "A", None, "B", None, None, "B"])

    def test_pin_and_return(self):
        app = QApplication.instance() or QApplication([])
        w = Overlay(confirm_exit=False)
        self.addCleanup(w.close)
        tid = str(uuid4())
        with patch("overlay.Monitor.start"):
            w.start_auto()
            self.assertFalse(w.fixed_action.isEnabled())
            with patch("overlay.QInputDialog.getText", return_value=("  ", True)):
                w.choose_id()
            self.assertTrue(w.automatic)
            self.assertEqual(len(w.workers), 1)
            old = w.generation
            data = (tid, view(Session(tid), 0))
            w.show_result(old, data)
            w.set_mode("large")
            w.fixed_action.trigger()
            self.assertEqual(w.workers[-1].target, ("id", tid))
            self.assertFalse(w.automatic)
            w.auto_action.trigger()
            w.show_result(old, data)
            self.assertIsNone(w.active_id)
            self.assertTrue(w.automatic)
            self.assertFalse(w.history_action.isEnabled())
