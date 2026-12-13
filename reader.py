"""Read only the explicitly selected JSONL file."""
import json
import os
import re
from pathlib import Path

from usage import Session, identifier


def rollout_id(name):
    match = re.fullmatch(r"rollout-.+?-([0-9a-fA-F-]{36})(?:_[0-9a-fA-F-]{36})?\.jsonl", name)
    return match[1].lower() if match else None


class Reader:
    def __init__(self, path, thread_id):
        self.path = Path(path)
        if not identifier(thread_id) or (self.path.name.startswith("rollout-")
                and rollout_id(self.path.name) != thread_id):
            raise ValueError("请核对绑定 ID 和文件名")
        self.thread_id = thread_id
        self.reset()

    def reset(self):
        self.identity = None
        self.offset = self.bad = 0
        self.pending = b""
        self.session = Session(self.thread_id)

    def poll(self, cancelled=None):
        with self.path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if identity != self.identity or stat.st_size < self.offset:
                self.reset()
                self.identity = identity
            stream.seek(self.offset)
            start = self.offset
            while self.offset < stat.st_size:
                if cancelled and cancelled():
                    break
                block = stream.read(min(65536, stat.st_size - self.offset))
                if not block:
                    break
                self.offset += len(block)
                lines = (self.pending + block).split(b"\n")
                self.pending = lines.pop()
                for line in lines:
                    try:
                        obj = json.loads(line.decode("utf-8"))
                    except (ValueError, RecursionError):
                        self.bad += 1
                        continue
                    if not isinstance(obj, dict):
                        self.bad += 1
                        continue
                    try:
                        self.session.apply(obj)
                    except ValueError:
                        self.reset()
                        raise
            return self.offset - start
