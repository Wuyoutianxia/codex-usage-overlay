"""Read the selected Codex page via Windows UI Automation, never log recency."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

import comtypes.client
import windows


def resolve(root, title, selected, pages, *, report=None):
    if (not title.strip() or not (selected or pages)
            or selected not in ([], [title]) or pages not in ([], [title])):
        return None
    index = Path(root).resolve().parent / "state_5.sqlite" if root else (
        Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve() / "state_5.sqlite")
    with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=.15)) as db:
        columns = {r[1] for r in db.execute("PRAGMA table_info(threads)")}
        display = "COALESCE(NULLIF(name, ''), title)" if "name" in columns else "title"
        rows = db.execute(f"SELECT id FROM threads WHERE {display} = ? COLLATE BINARY LIMIT 2",
                          (title,)).fetchall()
    if report and len(rows) != 1:
        report("会话同名 · 请粘贴 ID" if rows else "索引未匹配显示名称 · 可粘贴 ID")
    return str(UUID(rows[0][0])) if len(rows) == 1 else None


class ActivePage:
    def __init__(self, target, root):
        self.target, self.root = target, root
        self.previous = None
        self.last_window = None
        self.api = None
        self.reason = "正在确认会话"

    def read(self):
        self.reason = "请切到 Codex 窗口"
        hwnd = windows.foreground()
        if not self.target and windows.pid(hwnd) != os.getpid():
            self.last_window = windows.codex_target(hwnd)
        target = self.target or self.last_window
        if not target or windows.codex_target(target[0]) != target or windows.minimized(target[0]):
            return None
        self.reason = "未找到唯一会话页面"
        if self.api is None:
            comtypes.client.GetModule("UIAutomationCore.dll")
            from comtypes.gen import UIAutomationClient as u
            self.api = comtypes.client.CreateObject(u.CUIAutomation, interface=u.IUIAutomation)
        api = self.api
        window = api.ElementFromHandle(target[0])
        # TreeScope_Descendants, ControlTypeProperty, DocumentControlType.
        docs = window.FindAll(4, api.CreatePropertyCondition(30003, 50030))
        roots = [docs.GetElement(i) for i in range(docs.Length)]
        roots = [d for d in roots if d.CurrentAutomationId == "RootWebArea"]
        if len(roots) != 1:
            return None
        doc = roots[0]
        title = doc.CurrentName
        if not title:
            return None
        selected, pages = [], []
        # Only query UI metadata on tabs and buttons, never message text.
        buttons = api.CreateAndCondition(api.CreatePropertyCondition(30003, 50000),
                                         api.CreatePropertyCondition(30005, title))
        condition = api.CreateOrCondition(api.CreatePropertyCondition(30003, 50019), buttons)
        items = doc.FindAll(4, condition)
        for i in range(items.Length):
            item = items.GetElement(i)
            props = (item.CurrentAriaProperties or "").split(";")
            if item.CurrentControlType == 50019 and "selected=true" in props:
                # Split view may expose only the file panel's selected tab.
                if (item.CurrentAutomationId or "").startswith("app-shell-tab-fullscreen-primary:"):
                    selected.append(item.CurrentName)
            elif item.CurrentControlType == 50000 and "current=page" in props:
                pages.append(item.CurrentName)
        self.reason = "页面切换中"
        if doc.CurrentName != title or (selected and selected != [title]):
            return None
        if not selected and not pages:
            self.reason = "未识别会话 · 请展开侧栏"
            return None
        return resolve(self.root, title, selected, pages, report=self.set_reason)

    def set_reason(self, reason):
        self.reason = reason

    def poll(self):
        try:
            candidate = self.read()
        except (OSError, comtypes.COMError, sqlite3.Error, ValueError, AttributeError):
            self.api = None
            self.reason = "页面或索引暂不可用，重试中"
            candidate = None
        stable = candidate == self.previous
        self.previous = candidate
        if candidate:
            self.reason = "正在确认会话"
        return candidate if stable else None
