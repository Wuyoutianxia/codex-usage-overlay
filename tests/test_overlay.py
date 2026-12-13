import json
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
from PySide6.QtCore import QPoint
from pathlib import Path
from uuid import uuid4

from binding import by_file, by_id
from overlay import QApplication, Overlay


class OverlayTest(unittest.TestCase):
    def test_confirm_exit(self):
        from overlay import QMessageBox
        w = self.window
        w.confirm_exit = True
        try:
            from PySide6.QtCore import QTimer, Qt
            area = w.screen().availableGeometry()
            w.move(area.right() - w.width(), area.bottom() - w.height())
            self.app.processEvents()
            checks = []
            def answer():
                box = self.app.activeModalWidget()
                checks.append((box.parent() == w, bool(box.windowFlags() & Qt.WindowStaysOnTopHint),
                               box.defaultButton() == box.button(QMessageBox.No),
                               area.contains(box.frameGeometry()),
                               w.frameGeometry().intersects(box.frameGeometry())))
                box.button(QMessageBox.No if len(checks) == 1 else QMessageBox.Yes).click()
            QTimer.singleShot(100, answer)
            self.assertFalse(w.close())
            self.assertTrue(w.isVisible())
            QTimer.singleShot(100, answer)
            self.assertTrue(w.close())
            self.assertFalse(w.isVisible())
            self.assertEqual(checks, [(True,) * 5] * 2)
        finally:
            w.confirm_exit = False

    def test_account_quota_survives_switch(self):
        from overlay import view
        from usage import Session, Limit
        w = self.window
        a, b = Session(self.tid), Session(str(uuid4()))
        a.quota_updated = "2026-12-13T05:00:00+08:00"
        a.limits = {"primary": Limit(300, 91, 200), "secondary": Limit(10080, 30, 400)}
        def show(s, now=100):
            return view(s, now, w.quota)[3]
        first = show(a)
        self.assertEqual(show(b), first)
        w.show_result(0, ("自动", "正在确认会话"))
        self.assertIn("5h余9%", w.title.text())
        b.quota_updated = "2026-12-12T20:59:00Z"
        b.limits = {"primary": Limit(300, 10, 500)}
        self.assertEqual(show(b), first)
        self.assertIn("待刷新", show(b, 201)[0][0])
        b.quota_updated = "2026-12-12T21:05:00Z"
        self.assertEqual([r[1] for r in show(b)], [90, 70])
        self.assertEqual(a.limits["primary"].percent, 91)

    def test_alerts(self):
        from usage import Session, Turn, Usage, Limit
        from overlay import view
        s = Session(self.tid, current="a")
        w = self.window
        def update(model, sample, n=1):
            t = s.turns["a"] = Turn()
            for k in range(1, n + 1):
                t.usage = Usage(*(x * k for x in sample))
                t.consumption.record(model, Usage(*sample), t.usage)
            w.show_result(0, ("demo", view(s, 100)))
            return w.result[1][4]

        w.set_mode("small")
        sample = (493219, 490624, 1560, 494779)
        self.assertEqual(update("gpt-6.3-astra", sample)[0][:2], (2, "缓存"))
        self.assertIn("! 缓存", w.title.text())
        self.assertIn("本轮≈6.985 Cr", w.title.text())
        self.assertNotIn("demo", w.title.text())
        w.set_mode("large")
        self.assertIn("demo", w.title.text())
        self.assertIn("70%", w.hints[0].text())
        repeated = (50100, 50000, 50, 50150)
        self.assertEqual(update("gpt-6.3-astra", repeated, 10), ())
        self.assertEqual(update("gpt-6.3-astra", repeated, 20)[0][1], "消费")
        self.assertIn("20 次请求", w.hints[0].text())
        self.assertFalse(w.hints[0].isHidden())
        w.theme()
        self.assertTrue(w.title.styleSheet())
        self.assertEqual(update("gpt-6-luna", sample), ())
        self.assertTrue(w.hints[0].isHidden())
        self.assertFalse(w.title.styleSheet())
        self.assertEqual(update("gpt-6.3-astra", (20000, 1000, 50, 20050), 3)[0][:2], (2, "命中"))
        s.limits = {"a": Limit(300, 80, 101), "b": Limit(10080, 99, 99)}
        self.assertEqual(update("unknown", sample)[0][:2], (1, "额度"))
        s.limits["a"] = Limit(300, 90, 101)
        self.assertEqual([a[0] for a in update("gpt-6.3-astra", (100, 0, 9000, 9100))], [2, 1])

    def test_history(self):
        from usage import Session, Turn, Usage
        from overlay import view
        s = Session(self.tid)
        sample = Usage(1000, 900, 20, 1020)
        for model in ("unknown", "gpt-6.3-astra"):
            turn = Turn(usage=sample)
            turn.consumption.record(model, sample, sample)
            s.turns[model] = turn
        w = self.window
        w.show_result(0, ("demo", view(s, 0)))
        self.assertTrue(w.history_action.isEnabled())
        latest, older = w.result[1][-2]
        self.assertEqual(latest[3:], ("1/1", "100\n0.02", "20\n0.02", "900\n0.009", "1,020\n0.049"))
        self.assertEqual(older[-1], "1,020\n未知")
        w.show_result(0, ("绑定中", "正在核对"))
        self.assertFalse(w.history_action.isEnabled())

    def test_remaining(self):
        from usage import Session, Limit
        from overlay import view
        s = Session(self.tid)
        w = self.window
        for used, left in [(67, 33), (0, 100), (100, 0), (None, None)]:
            s.limits = {"primary": Limit(300, used, 100), "secondary": Limit(10080, 24, 100)}
            w.set_mode("small")
            w.show_result(0, ("demo", view(s, 0)))
            expected = "未知" if left is None else f"{left}%"
            self.assertIn("5h 余" + expected, w.title.text())
            self.assertIn("7d 余76%", w.title.text())
            w.set_mode("large")
            self.assertIn("剩余 " + expected, w.bars[0][0].text())
            self.assertEqual(w.bars[0][1].value(), -1 if left is None else left)
            self.assertEqual(w.bars[1][1].value(), 76)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.tid = str(uuid4())
        date = self.root / "2024/02/01"
        date.mkdir(parents=True)
        self.file = date / f"rollout-time-{self.tid}.jsonl"
        self.file.touch()
        self.window = Overlay(self.root, confirm_exit=False)
        self.window.show()

    def tearDown(self):
        self.window.close()
        for worker in self.window.workers:
            self.assertTrue(worker.wait(3000))
        self.app.processEvents()

    def until(self, condition):
        deadline = time.monotonic() + 4
        while not condition() and time.monotonic() < deadline:
            self.app.processEvents()
            time.sleep(.02)
        self.assertTrue(condition())

    def append(self, n):
        data = {"type": "token_usage_record", "payload": {"thread_id": self.tid,
                "turn_id": "a", "turn_token_usage": {"input_tokens": n,
                "cached_input_tokens": 10, "output_tokens": 3, "total_tokens": n+3}}}
        with self.file.open("a") as f:
            f.write(json.dumps(data) + "\n")

    def test_explicit(self):
        self.assertEqual(by_file(self.file).thread_id, self.tid)
        self.assertEqual(by_id(self.tid, self.root).path, self.file)
        with self.assertRaises(ValueError):
            by_id("../*", self.root)
        with self.assertRaises(ValueError):
            by_id(str(uuid4()), self.root)
        (self.file.parent / f"rollout-duplicate-{self.tid}.jsonl").touch()
        with self.assertRaises(ValueError):
            by_id(self.tid, self.root)

    def test_same_thread_rotation(self):
        root = self.root / "sessions"
        root.mkdir()
        first = root / self.file.name
        second = root / f"rollout-next-{self.tid}_{uuid4()}.jsonl"
        self.file = first
        self.append(20)
        self.file = second
        self.append(50)
        self.assertEqual(by_file(second).thread_id, self.tid)
        db = sqlite3.connect(self.root / "state_5.sqlite")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE threads(id TEXT PRIMARY KEY, rollout_path TEXT)")
        db.execute("INSERT INTO threads VALUES (?,?)", (self.tid, str(first)))
        db.commit()
        reader = by_id(self.tid, root)
        reader.poll()
        self.assertIs(by_id(self.tid, root, reader), reader)
        self.window.root = root
        self.window.bind("id", self.tid)
        self.until(lambda: self.window.values[0].text() == "10")
        db.execute("UPDATE threads SET rollout_path=?", (str(second),))
        db.commit()
        self.until(lambda: self.window.values[0].text() == "40")
        db.execute("UPDATE threads SET rollout_path=?", (str(root / f"rollout-next-{uuid4()}.jsonl"),))
        db.commit()
        with self.assertRaises(ValueError):
            by_id(self.tid, root, reader)

    def test_auto_switch_wait_pin_and_receive(self):
        w = self.window
        self.append(30)
        with patch("overlay.ActivePage") as factory:
            page = factory.return_value
            page.poll.return_value = self.tid
            page.reason = "正在确认会话"
            w.start_auto()
            self.until(lambda: "↑20" in w.title.text())
            page.poll.return_value = None
            self.until(lambda: not w.fixed_action.isEnabled())
            self.assertNotIn("↑20", w.title.text())
            self.tid = str(uuid4())
            self.file = self.file.with_name(f"rollout-time-{self.tid}.jsonl")
            self.file.touch()
            page.poll.return_value = self.tid
            self.until(lambda: w.active_id == self.tid)
            self.assertIn("等待匹配", w.title.text())
            w.fixed_action.trigger()
            self.append(90)
            self.until(lambda: "↑80" in w.title.text())
            self.assertFalse(w.automatic)
            self.assertTrue(w.isVisible())

    def test_refresh_and_rebind(self):
        w = self.window
        w.set_mode("large")
        w.bind("id", self.tid)
        self.until(lambda: "等待匹配" in w.title.text())
        self.append(20)
        self.until(lambda: w.values[0].text() == "10")
        self.append(40)
        self.until(lambda: w.values[0].text() == "30")
        w.fold.click()
        self.app.processEvents()
        self.assertTrue(w.body.isHidden())
        self.assertGreaterEqual(w.title.width(), w.title.sizeHint().width())
        self.assertIn("30", w.title.text())
        w.set_mode("large")
        w.theme()
        self.assertFalse(w.dark)
        old, result = w.generation, w.result
        w.bind("file", self.file)
        self.until(lambda: w.body.isVisible())
        w.bind("id", "invalid")
        self.until(lambda: "未绑定" in w.title.text())
        w.show_result(old, result)
        self.assertTrue(w.body.isHidden())
        self.assertNotIn(self.tid[-6:], w.title.text())

    def test_hover_and_fixed_sizes(self):
        w = self.window
        self.append(55)
        w.bind("id", self.tid)
        self.until(lambda: "↑45" in w.title.text())
        self.assertTrue(w.compact)
        self.assertLess(w.height(), 40)
        with patch("overlay.QCursor") as cursor:
            cursor.pos.return_value = w.geometry().center()
            w.sync_hover()
            self.assertTrue(w.body.isVisible())
            cursor.pos.return_value = QPoint(-100, -100)
            w.sync_hover()
            self.assertTrue(w.body.isHidden())
            w.sizes.actions()[2].trigger()
            w.sync_hover()
            self.assertTrue(w.body.isVisible())
            w.sizes.actions()[1].trigger()
            cursor.pos.return_value = w.geometry().center()
            w.sync_hover()
            self.assertTrue(w.body.isHidden())
