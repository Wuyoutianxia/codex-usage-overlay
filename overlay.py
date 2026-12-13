"""Windows single-session monitor. No session history or paths persisted."""
import argparse
import os
import sys
import time
from datetime import datetime
from threading import Event, Lock

from PySide6.QtCore import Qt, QThread, Signal, QTimer, QPoint
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QInputDialog, QLabel, QMenu, QProgressBar, QPushButton, QVBoxLayout)

from binding import by_file, by_id
from active import ActivePage, comtypes
from usage import observed
import windows
from quota import describe, spending_alert
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QDialog, QMessageBox, QTableWidget, QTableWidgetItem
from PySide6.QtGui import QActionGroup, QCursor


def local(stamp, fmt="%H:%M:%S"):
    try:
        return datetime.fromisoformat(stamp).astimezone().strftime(fmt)
    except (TypeError, ValueError, OverflowError, OSError):
        return "未知"


def number(n):
    return f"{n:,}" if n is not None else "未知"


def history_rows(session):
    for turn in reversed(session.turns.values()):
        m = turn.usage.metrics() if turn.usage else {}
        c = turn.consumption
        known = c.valid and bool(c.costs)
        models = " + ".join(k.removeprefix("gpt-") for k in c.costs)

        def cell(key, cost):
            return number(m.get(key)) + "\n" + (f"{cost:.6g}" if known else "未知")

        yield (local(turn.started, "%m-%d %H:%M:%S"), turn.status,
               models if known else "待核对",
               f"{c.hits}/{c.requests}" if c.complete and c.requests else "未知",
               cell("未缓存输入", c.input_cost), cell("输出", c.output_cost),
               cell("缓存输入", c.cache_cost), cell("总量", sum(c.costs.values())))


class LatestQuota:
    """Keep account snapshots in memory, separate from each turn's estimates."""
    def __init__(self):
        self.lock = Lock()
        self.windows = {}

    def snapshot(self, session=None):
        with self.lock:
            if session and session.quota_updated:
                try:
                    stamp = datetime.fromisoformat(session.quota_updated).timestamp()
                except (TypeError, ValueError, OverflowError, OSError):
                    stamp = None
                for limit in session.limits.values():
                    if stamp is None or limit.minutes not in (300, 10080) or limit.percent is None:
                        continue
                    old = self.windows.get(limit.minutes)
                    if not old or stamp > old[0]:
                        self.windows[limit.minutes] = (stamp, session.quota_updated, limit)
            rows = [self.windows[k] for k in sorted(self.windows)]
            return [r[2] for r in rows], min(rows, default=(0, None), key=lambda r: r[0])[1]


def view(session, now, quota=None):
    turn = session.turns.get(session.current)
    status = turn.status if turn else "无法按轮统计"
    if status == "进行中":
        status += " · 截至上次记录"
    m = turn.usage.metrics() if turn and turn.usage else {}
    if m.get("口径") == "口径变化":
        status += " · 口径变化"
    values = (number(m.get("未缓存输入")), number(m.get("输出")),
              m.get("缓存命中") or "未知", number(m.get("总量")))
    total = session.cumulative
    if total is None:
        total = observed([t.usage for t in session.turns.values() if t.usage])
    source = "会话累计 Token" if session.cumulative else "已观测 Token"
    details = f"缓存输入 {number(m.get('缓存输入'))}    {source} {number(total.total if total else None)}"
    previous = next((t for k, t in reversed(session.turns.items())
                     if k != session.current and t.status == "已完成" and t.usage), None)
    if previous:
        last = previous.usage.metrics()
        details += f"\n上轮完成    未缓存 {number(last['未缓存输入'])}    输出 {number(last['输出'])}"
        details += "\n" + previous.consumption.cache_summary(previous.usage.cached)
    limits = []
    if turn:
        history = [t.consumption for t in session.turns.values()
                   if t is not turn and t.status == "已完成"]
        details += "\n" + describe(turn, history)
    alerts = []
    spending = spending_alert(turn)
    if spending:
        alerts.append(spending)
    low = []
    snapshots, stamp = quota.snapshot(session) if quota else (session.limits.values(), session.quota_updated)
    for limit in snapshots:
        item = limit.metrics(now)
        percent = None if limit.percent is None else 100 - limit.percent
        label = f"{item['窗口'] or '未知'}  剩余 " + ("未知" if percent is None else f"{percent:g}%")
        if item["状态"] == "待刷新":
            label += " 待刷新"
        elif percent is not None and percent <= 20 and item["窗口"]:
            low.append((percent, item["窗口"]))
        limits.append((label, percent, local(item["本地重置时间"], "%m-%d %H:%M")))
    if low:
        remaining = "、".join(f"{name}余 {p:g}%" for p, name in low)
        alerts.append((2 if min(low)[0] <= 10 else 1, "额度", remaining + " · 长任务可等重置后再跑"))
    alerts.sort(key=lambda a: -a[0])
    updated = f"用量 {local(session.updated)}    额度 {local(stamp)}"
    cost = None
    if turn and turn.consumption.valid and turn.consumption.costs:
        cost = sum(turn.consumption.costs.values())
    return status, values, details, tuple(limits), tuple(alerts), cost, tuple(history_rows(session)), updated


class Monitor(QThread):
    changed = Signal(int, object)

    def __init__(self, generation, target, root, quota):
        super().__init__()
        self.generation = generation
        self.target = target
        self.quota = quota
        self.root = root
        self.stop = Event()

    def run(self):
        if self.target[0] != "auto":
            return self.monitor(None)
        comtypes.CoInitializeEx(0)
        try:
            self.monitor(ActivePage(self.target[1], self.root))
        finally:
            comtypes.CoUninitialize()

    def monitor(self, page):
        reader = None
        last = None
        check_at = 0
        mode, value = self.target
        while not self.stop.is_set():
            try:
                if page:
                    tid = page.poll()
                    if self.stop.is_set():
                        return
                    if not tid:
                        check_at = 0
                        result = ("自动", page.reason)
                        if result != last:
                            self.changed.emit(self.generation, result)
                            last = result
                        self.stop.wait(.6)
                        continue
                    mode, value = "id", tid
                    if reader and reader.thread_id != tid:
                        reader, check_at = None, 0
                if mode == "id" and time.monotonic() >= check_at:
                    reader = by_id(value, self.root, reader)
                    check_at = time.monotonic() + 3
                elif reader is None:
                    reader = by_file(value) if mode == "file" else by_id(value, self.root)
                reader.poll(self.stop.is_set)
                if self.stop.is_set():
                    return
                if reader.session.verified:
                    data = view(reader.session, time.time(), self.quota)
                    result = (reader.thread_id if page else "…" + reader.thread_id[-6:], data)
                else:
                    result = (reader.thread_id if page else "…" + reader.thread_id[-6:],
                              "等待匹配的用量记录")
            except OSError:
                short = "…" + reader.thread_id[-6:] if reader else "未绑定"
                result = (short, "暂停 · 文件不可读，正在重试")
            except ValueError:
                if not page:
                    self.changed.emit(self.generation, ("未绑定", "请核对会话 ID 和文件"))
                    return
                reader, check_at = None, 0
                result = ("…" + value[-6:], "日志路径或会话 ID 不匹配，重试中")
            if result != last:
                self.changed.emit(self.generation, result)
                last = result
            self.stop.wait(0.8)


class Overlay(QFrame):
    def __init__(self, root=None, settings=None, *, confirm_exit=True):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Codex 用量")
        self.root = root
        self.generation = 0
        self.confirm_exit = confirm_exit
        self.exit_with_target = False
        self.quota = LatestQuota()
        self.workers = []
        self.settings = settings
        self.mode = settings.value("mode", "auto") if settings else "auto"
        if self.mode not in ("auto", "small", "large"):
            self.mode = "auto"
        self.compact = self.mode != "large"
        self.hover = QTimer(self)
        self.hover.setSingleShot(True)
        self.hover.timeout.connect(self.sync_hover)
        self.dark = True
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(13, 9, 13, 10)
        self.outer.setSpacing(8)
        top = QHBoxLayout()
        self.outer.addLayout(top)
        self.title = self.label("Codex 用量")
        top.addWidget(self.title, 1)
        self.menu = QMenu(self)
        self.sizes = QActionGroup(self)
        for mode, label in (("auto", "小窗 · 悬停展开"), ("small", "固定小窗"), ("large", "固定大窗")):
            action = self.menu.addAction(label)
            action.setCheckable(True)
            action.setData(mode)
            self.sizes.addAction(action)
            action.setChecked(mode == self.mode)
        self.sizes.triggered.connect(lambda action: self.set_mode(action.data()))
        self.menu.aboutToHide.connect(lambda: self.hover.start(300))
        self.history_action = self.menu.addAction("历史对话消耗…", self.show_history)
        self.history_action.setEnabled(False)
        self.menu.addSeparator()
        self.automatic = True
        self.active_id = None
        self.sessions = QActionGroup(self)
        self.auto_action = self.menu.addAction("自动跟随会话")
        self.fixed_action = self.menu.addAction("固定会话")
        for action in (self.auto_action, self.fixed_action):
            action.setCheckable(True)
            self.sessions.addAction(action)
        self.auto_action.setChecked(True)
        self.auto_action.triggered.connect(self.start_auto)
        self.fixed_action.triggered.connect(self.freeze)
        self.menu.addAction("粘贴会话 ID", self.choose_id)
        self.menu.addAction("选择日志文件", self.choose_file)
        self.follow_action = self.menu.addAction("跟随窗口…", self.select_target)
        self.target = None
        self.select_until = 0
        self.follow_timer = QTimer(self)
        self.follow_timer.setInterval(40)
        self.follow_timer.timeout.connect(self.track)
        self.drag_start = None
        self.menu.addSeparator()
        self.menu.addAction("切换深浅色", self.theme)
        for opacity in (100, 90, 75, 60):
            self.menu.addAction(f"不透明度 {opacity}%", lambda checked=False, p=opacity:
                                self.setWindowOpacity(p / 100))
        self.menu.addAction("退出", self.close)
        options = QPushButton("绑定 / 设置")
        options.clicked.connect(lambda: self.menu.popup(options.mapToGlobal(options.rect().bottomLeft())))
        self.options = options
        self.fold = QPushButton("−")
        self.fold.clicked.connect(self.toggle)
        top.addWidget(self.fold)
        close = QPushButton("×")
        close.clicked.connect(self.close)
        top.addWidget(close)
        self.close_button = close
        top.addWidget(options)
        self.body = QFrame()
        self.outer.addWidget(self.body)
        box = QVBoxLayout(self.body)
        box.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        box.addLayout(grid)
        self.values = []
        for i, key in enumerate(("未缓存输入", "输出", "缓存命中", "本轮总量")):
            row, col = i // 2, i % 2
            grid.addWidget(self.label(key, "muted"), row * 2, col)
            value = self.label("未知", "value")
            grid.addWidget(value, row * 2 + 1, col)
            grid.setColumnStretch(col, 1)
            self.values.append(value)
        self.details = self.label("", "muted")
        box.addWidget(self.details)
        self.hints = [self.label(""), self.label("")]
        for hint in self.hints:
            box.addWidget(hint)
        self.bars = []
        for _ in range(2):
            line = QHBoxLayout()
            box.addLayout(line)
            label, reset = self.label(""), self.label("", "muted")
            bar = QProgressBar()
            bar.setTextVisible(False)
            bar.setFixedHeight(6)
            line.addWidget(label)
            line.addWidget(bar, 1)
            line.addWidget(reset)
            self.bars.append((label, bar, reset))
        self.updated = self.label("", "muted")
        box.addWidget(self.updated)
        self.paint_theme()
        self.show_result(0, ("未绑定", "请选择会话"))
        self.move(QApplication.primaryScreen().availableGeometry().right() - 430, 60)

    def label(self, text, name=""):
        label = QLabel(text)
        label.setObjectName(name)
        label.setTextFormat(Qt.PlainText)
        label.setAttribute(Qt.WA_TransparentForMouseEvents)
        return label

    def theme(self):
        self.dark = not self.dark
        self.paint_theme()
        self.show_result(self.generation, self.result)

    def highlight(self, label, level):
        colors = ("", "#ffbc59", "#ff7676") if self.dark else ("", "#995000", "#be202a")
        label.setStyleSheet(f"color:{colors[level]};font-weight:bold" if level else "")

    def paint_theme(self):
        bg, fg, muted, track, accent = (
            ("#15212c", "#f1f6fc", "#a9bdcf", "#304255", "#64dfc0") if self.dark else
            ("#f8fafc", "#162339", "#485f75", "#dce7ef", "#087864"))
        self.setStyleSheet(f"""
        QFrame, QMenu, QDialog {{background:{bg}; color:{fg}; font: 13px "Microsoft YaHei UI"}}
        QHeaderView::section {{background:{track}; color:{fg}; padding:5px; border:0}}
        QTableWidget {{gridline-color:{track}; selection-background-color:{track}; selection-color:{fg}}}
        QLabel#muted {{color:{muted}; font-size:12px}}
        QLabel#mini {{color:{accent}; font: 12px "Microsoft YaHei UI"}}
        QPushButton#mini {{padding:1px 5px;font:bold 13px "Segoe UI"}}
        QLabel#value {{font: bold 21px "Segoe UI"; color:{accent}}}
        QPushButton {{background:{track}; color:{fg}; border:0; padding:4px 7px; border-radius:4px}}
        QPushButton:hover, QMenu::item:selected {{background:{accent};color:{bg}}}
        QProgressBar {{background:{track};border:0;border-radius:3px}}
        QProgressBar::chunk {{background:{accent};border-radius:3px}}
        """)

    def show_history(self):
        short, data = self.result
        if self.active_id:
            short = "…" + self.active_id[-6:]
        rows = data[-2]
        dialog = QDialog(self)
        dialog.setWindowTitle(f"历史对话消耗 {short}")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel(f"当前日志共 {len(rows)} 轮 · 最新在前    每格上行为 Token，下行为标准估算 Credits"))
        table = QTableWidget(len(rows), 8)
        layout.addWidget(table)
        table.setHorizontalHeaderLabels(["时间", "状态", "模型", "缓存命中/请求", "未缓存输入", "输出", "缓存输入", "合计"])
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.verticalHeader().hide()
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignCenter)
                table.setItem(i, j, item)
        table.resizeColumnsToContents()
        for j in range(table.columnCount()):
            table.setColumnWidth(j, table.columnWidth(j) + 14)
        table.verticalHeader().setDefaultSectionSize(table.fontMetrics().height() * 2 + 12)
        area = self.screen().availableGeometry()
        dialog.resize(min(area.width() - 32, table.horizontalHeader().length() + 52),
                      min(area.height() - 64, 510))
        dialog.move(area.center() - dialog.rect().center())
        dialog.exec()
        dialog.deleteLater()

    def choose_id(self):
        value, ok = QInputDialog.getText(self, "绑定会话", "完整会话 ID")
        if ok and value.strip():
            self.bind("id", value)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择会话", "", "Codex (rollout-*.jsonl)")
        if path:
            self.bind("file", path)

    def start_auto(self):
        self.bind("auto", self.target)

    def freeze(self):
        if self.automatic:
            if self.active_id:
                self.bind("id", self.active_id)
            else:
                self.auto_action.setChecked(True)

    def bind(self, mode, value):
        self.automatic = mode == "auto"
        self.active_id = None
        (self.auto_action if self.automatic else self.fixed_action).setChecked(True)
        for old in self.workers:
            old.stop.set()
        self.generation += 1
        self.show_result(self.generation, ("绑定中", "正在核对"))
        worker = Monitor(self.generation, (mode, value), self.root, self.quota)
        worker.changed.connect(self.show_result, Qt.QueuedConnection)
        worker.finished.connect(self.cleanup)
        self.workers.append(worker)
        worker.start()

    def cleanup(self):
        self.workers = [w for w in self.workers if not w.isFinished()]

    def show_result(self, generation, result):
        if generation != self.generation:
            return
        short, data = result
        ready = not isinstance(data, str)
        if self.automatic:
            self.active_id = short if len(short) == 36 else None
            if self.active_id:
                short = "…" + short[-6:]
        self.fixed_action.setEnabled(not self.automatic or bool(self.active_id))
        self.fixed_action.setText("固定会话" if self.fixed_action.isEnabled() else "固定会话（待识别）")
        self.result = result
        self.history_action.setEnabled(ready and bool(data[-2]))
        self.setWindowTitle(f"Codex 用量 {short} · {data[-1] if ready else data}")
        self.body.setVisible(ready and not self.compact)
        self.fold.setVisible(not self.compact)
        self.close_button.setVisible(not self.compact)
        self.options.setText("⋯" if self.compact else "绑定 / 设置")
        self.options.setToolTip("窗口大小、绑定与设置")
        self.outer.setContentsMargins(*((8, 4, 5, 4) if self.compact else (13, 9, 13, 10)))
        for widget in (self.title, self.options):
            name = "mini" if self.compact else ""
            if widget.objectName() != name:
                widget.setObjectName(name)
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        alerts = data[4] if ready else ()
        self.highlight(self.title, alerts[0][0] if alerts else 0)
        for i, hint in enumerate(self.hints):
            hint.setVisible(i < len(alerts))
            if i < len(alerts):
                level, _, message = alerts[i]
                self.highlight(hint, level)
                hint.setText(("! " if level == 2 else "△ ") + message)
        if ready:
            status, values, details, limits, _, cost, _, updated = data
            for label, value in zip(self.values, values):
                label.setText(value)
            self.details.setText(details)
            self.updated.setText("更新于    " + updated)
            for i, (label, bar, reset) in enumerate(self.bars):
                visible = i < len(limits)
                label.setVisible(visible or i == 0)
                bar.setVisible(visible)
                reset.setVisible(visible)
                if visible:
                    text, percent, when = limits[i]
                    label.setText(text)
                    if percent is None:
                        bar.reset()
                    else:
                        bar.setValue(round(percent))
                    reset.setText("重置 " + when)
                else:
                    label.setText("额度未知")
            if self.compact:
                quota = "  ".join(q[0].replace(" ", "").replace("小时", "h ").replace("天", "d ")
                                  .replace("剩余", "余").replace("待刷新", "过期") for q in limits) or "额度未知"
                state = status.split(" · ")[0].removeprefix("已")
                spend = f"本轮≈{cost:.4g} Cr" if cost is not None else "本轮 — Cr"
                status = f"{spend}  {state}  ↑{values[0]}  ↓{values[1]}  {quota}"
                if alerts:
                    status = ("! " if alerts[0][0] == 2 else "△ ") + alerts[0][1] + "  " + status
        else:
            status = data
            for limit in self.quota.snapshot()[0]:
                name = "5h" if limit.minutes == 300 else "7d"
                stale = "过期" if limit.reset is not None and time.time() >= limit.reset else ""
                status += f"  {name}余{100 - limit.percent:g}%{stale}"
        self.title.setText(status if self.compact else f"Codex 用量   {short}   {status}")
        if self.select_until == float("inf"):
            self.title.setText("等待 Codex 窗口进入前台")
        elif self.select_until:
            self.title.setText("请在 10 秒内切到目标 Codex 窗口")
        self.setToolTip("↑ 未缓存输入    ↓ 输出    5h / 7d 剩余额度" if self.mode == "small" else "")
        self.title.setMinimumWidth(0)
        self.title.setMinimumWidth(self.title.sizeHint().width())
        self.setMinimumWidth(0 if self.compact else 404)
        self.fit()
        QTimer.singleShot(0, self.fit)

    def fit(self):
        self.outer.activate()
        self.adjustSize()
        if self.target:
            self.track()
            return
        area = self.screen().availableGeometry()
        self.move(max(area.left(), min(self.x(), area.right() - self.width() + 1)),
                  max(area.top(), min(self.y(), area.bottom() - self.height() + 1)))

    def toggle(self):
        self.set_mode("small")

    def set_mode(self, mode):
        self.mode = mode
        if self.settings:
            self.settings.setValue("mode", mode)
        for action in self.sizes.actions():
            action.setChecked(action.data() == mode)
        self.set_compact(mode != "large")

    def set_compact(self, compact):
        if compact == self.compact:
            return
        self.compact = compact
        self.show_result(self.generation, self.result)

    def enterEvent(self, event):
        self.hover.start(160)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hover.start(320)
        super().leaveEvent(event)

    def sync_hover(self):
        if self.mode != "auto" or self.drag_start is not None:
            return
        if self.menu.isVisible() or QApplication.activeModalWidget():
            self.hover.start(300)
            return
        self.set_compact(not self.isVisible() or not self.geometry().contains(QCursor.pos()))

    def follow_on_start(self):
        target = windows.codex_target(windows.foreground())
        if target:
            self.attach(target)
            return
        self.select_until = float("inf")
        self.follow_action.setText("停止跟随")
        self.follow_timer.start(250)
        self.show_result(self.generation, self.result)
        self.show()

    def select_target(self):
        if self.target or self.select_until:
            self.detach()
            return
        self.select_until = time.monotonic() + 10
        self.follow_timer.setInterval(150)
        self.follow_action.setText("取消选择")
        self.show_result(self.generation, self.result)
        self.follow_timer.start()

    def detach(self):
        self.follow_timer.stop()
        self.select_until = 0
        self.target = None
        if self.automatic and self.workers:
            self.start_auto()
        self.follow_action.setText("跟随窗口…")
        self.show()
        self.show_result(self.generation, self.result)

    def track(self):
        active = windows.foreground()
        if self.select_until:
            if time.monotonic() >= self.select_until:
                self.detach()
                return
            target = windows.codex_target(active)
            if not target:
                return
            self.attach(target)
            return
        if not self.target or self.drag_start is not None:
            return
        hwnd, process = self.target
        if windows.pid(hwnd) != process:
            if self.exit_with_target:
                self.follow_timer.stop()
                QApplication.quit()
                return
            self.detach()
            return
        if QApplication.activeModalWidget() or self.menu.isVisible():
            return
        if (windows.minimized(hwnd) or not windows.visible(hwnd)
                or (active != hwnd and windows.pid(active) != os.getpid())):
            self.hide()
            return
        point = windows.position(hwnd, self.size(), self.offset)
        if point is not None and point != self.pos():
            self.move(point)
        if not self.isVisible():
            self.show()

    def attach(self, target):
        self.target = target
        # Three 46 DIP caption buttons plus a 12 DIP gap.
        self.offset = QPoint(-150, 3)
        self.select_until = 0
        self.follow_timer.setInterval(40)
        if self.automatic and self.workers:
            self.start_auto()
        self.follow_action.setText("停止跟随")
        self.follow_timer.start()
        self.show_result(self.generation, self.result)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag_start = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            self.move(event.globalPosition().toPoint() - self.drag_start)

    def mouseReleaseEvent(self, event):
        if self.drag_start is not None:
            self.drag_start = None
            if self.target:
                point = windows.position(self.target[0], self.size(), self.offset)
                if point is not None:
                    self.offset += self.pos() - point
            self.fit()

    def ask_exit(self):
        box = QMessageBox(QMessageBox.Question, "退出用量浮窗",
                          "确定关闭浮窗并停止监测吗？", QMessageBox.Yes | QMessageBox.No, self)
        box.setOption(QMessageBox.Option.DontUseNativeDialog)
        box.setWindowFlag(Qt.WindowStaysOnTopHint)
        box.setDefaultButton(QMessageBox.No)
        box.setModal(True)
        box.show()
        area = self.screen().availableGeometry()
        frame = box.frameGeometry()
        frame.moveCenter(self.frameGeometry().center())
        frame.moveLeft(max(area.left(), min(frame.left(), area.right() - frame.width() + 1)))
        frame.moveTop(max(area.top(), min(frame.top(), area.bottom() - frame.height() + 1)))
        box.move(frame.topLeft())
        box.raise_()
        box.activateWindow()
        answer = box.exec()
        box.deleteLater()
        return answer == QMessageBox.Yes

    def closeEvent(self, event):
        if self.confirm_exit and not self.ask_exit():
            event.ignore()
            return
        self.follow_timer.stop()
        self.target = None
        for worker in self.workers:
            worker.stop.set()
        super().closeEvent(event)
        QApplication.quit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root")
    parser.add_argument("--follow-hwnd", type=int)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--file")
    target.add_argument("--thread-id")
    args = parser.parse_args()
    if not windows.claim_instance("overlay"):
        return
    app = QApplication([sys.argv[0]])
    app.setQuitOnLastWindowClosed(False)
    window = Overlay(args.root, QSettings("LocalTools", "CodexUsageMonitor"))
    window.exit_with_target = True
    follow = windows.codex_target(args.follow_hwnd) if args.follow_hwnd else None
    if follow:
        window.attach(follow)
    elif not args.follow_hwnd:
        window.follow_on_start()
    else:
        return
    if args.file:
        window.bind("file", args.file)
    elif args.thread_id:
        window.bind("id", args.thread_id)
    else:
        window.start_auto()
    app.exec()
    for worker in window.workers:
        worker.stop.set()
        worker.wait()


if __name__ == "__main__":
    main()
