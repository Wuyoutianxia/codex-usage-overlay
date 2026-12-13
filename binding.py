"""Explicit local session selection. Never rank files by modification time."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import UUID

from reader import Reader, rollout_id


def by_file(path):
    path = Path(path)
    tid = rollout_id(path.name)
    if not tid:
        raise ValueError
    return Reader(path, str(UUID(tid)))


def indexed_path(tid, root):
    """Only consult the bound thread's pointer, never its title or messages."""
    index = root.parent / "state_5.sqlite"
    if root.name != "sessions" or not index.is_file():
        return None
    try:
        with closing(sqlite3.connect(index.as_uri() + "?mode=ro", uri=True, timeout=.15)) as db:
            row = db.execute("SELECT rollout_path FROM threads WHERE id=?", (tid,)).fetchone()
    except sqlite3.Error as error:
        raise OSError("暂时无法读取会话索引") from error
    if not row or not row[0]:
        return None
    path = Path(row[0].removeprefix("\\\\?\\")).resolve()
    if not path.is_relative_to(root) or rollout_id(path.name) != tid:
        raise ValueError
    return path


def by_id(value, root=None, current=None):
    tid = str(UUID(value.strip()))
    root = Path(root) if root else Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    root = root.resolve()
    path = indexed_path(tid, root)
    if path:
        if current and current.path == path and current.thread_id == tid:
            return current
        return Reader(path, tid)
    paths = [p for p in root.glob(f"????/??/??/rollout-*-{tid}*.jsonl")
             if rollout_id(p.name) == tid]
    if len(paths) != 1:
        raise ValueError
    return current if current and current.path == paths[0] else by_file(paths[0])
