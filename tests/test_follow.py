import os
import unittest
from unittest.mock import patch
from ctypes.wintypes import RECT

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtTest import QTest

import windows
from overlay import Overlay, QApplication


class FollowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_scale_and_clamp(self):
        area = QRect(-2560, 0, 1707, 920)
        bounds = RECT(-2560, 30, -1060, 1250)
        self.assertEqual(windows.anchor(bounds, area.topLeft(), 1.5, area,
                                        QSize(400, 200), QPoint(-10, 60)), QPoint(-1970, 80))
        self.assertEqual(windows.anchor(bounds, area.topLeft(), 1.5, area,
                                        QSize(400, 200), QPoint(2000, 2000)), QPoint(-1253, 720))

    def test_selection_timeout(self):
        w = Overlay(confirm_exit=False)
        self.addCleanup(w.close)
        w.select_target()
        w.select_until = 1
        w.track()
        self.assertFalse(w.follow_timer.isActive())
        self.assertIsNone(w.target)
        self.assertTrue(w.isVisible())

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_native_window(self):
        if self.app.platformName() != "windows":
            self.skipTest("requires a native window")
        from PySide6.QtWidgets import QWidget
        target = QWidget()
        target.setAttribute(Qt.WA_ShowWithoutActivating)
        target.setGeometry(50, 50, 720, 400)
        target.show()
        self.addCleanup(target.close)
        w = Overlay(confirm_exit=False)
        self.addCleanup(w.close)
        w.show()
        w.set_mode("large")
        hwnd = int(target.winId())
        self.assertIsNone(windows.codex_target(hwnd))
        with patch("windows.foreground", return_value=hwnd) as active, patch(
                "windows.codex_target", return_value=(hwnd, os.getpid())):
            w.select_target()
            QTest.qWait(250)
            self.assertTrue(w.target)
            before = w.pos()
            target.move(target.pos() + QPoint(40, 30))
            QTest.qWait(250)
            self.assertEqual(w.pos() - before, QPoint(40, 30))
            before = w.pos()
            QTest.mousePress(w, Qt.LeftButton, pos=QPoint(20, 20))
            QTest.mouseMove(w, QPoint(50, 30))
            QTest.mouseRelease(w, Qt.LeftButton, pos=QPoint(50, 30))
            QTest.qWait(200)
            self.assertEqual(w.pos() - before, QPoint(30, 10))
            target.showMinimized()
            QTest.qWait(250)
            self.assertTrue(windows.minimized(hwnd))
            self.assertTrue(w.isHidden())
            target.showNormal()
            QTest.qWait(250)
            self.assertTrue(w.isVisible())
            active.return_value = None
            QTest.qWait(250)
            self.assertTrue(w.isHidden())
            active.return_value = hwnd
            QTest.qWait(250)
            self.assertTrue(w.isVisible())
            target.destroy()
            QTest.qWait(250)
            self.assertIsNone(w.target)
            self.assertTrue(w.isVisible())
