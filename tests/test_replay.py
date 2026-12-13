import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from reader import Reader
from usage import Session, Usage

DEMO = Path(__file__).parent / "fixtures" / "demo.jsonl"


def sample(tid, n, cumulative=None):
    return {"type": "token_usage_record", "payload": {
        "thread_id": "demo01", "turn_id": tid, "turn_token_usage": {"total_tokens": n},
        "thread_token_usage": {"total_tokens": cumulative}}}


def event(kind, tid=None):
    return {"type": "event_msg", "payload": {"type": kind, "turn_id": tid}}


class Replay(unittest.TestCase):
    def test_cli(self):
        command = [sys.executable, str(DEMO.parents[2] / "replay.py"), str(DEMO), "--thread-id"]
        report = json.loads(subprocess.check_output(command + ["demo01"]).decode("utf-8"))
        self.assertEqual(report["累计"]["总量"], 493797)
        self.assertEqual(report["逐轮"][1]["用量"], "未知")
        failed = subprocess.run(command + ["wrong"], capture_output=True)
        self.assertNotEqual(failed.returncode, 0)
        self.assertFalse(failed.stdout)

    def test_binding(self):
        with self.assertRaises(ValueError):
            Reader("rollout-time-other.jsonl", "demo01")
        with self.assertRaises(ValueError):
            self.s.apply({"type": "session_meta", "payload": {"id": "other"}})

    def setUp(self):
        self.s = Session("demo01")
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.jsonl"
        self.r = Reader(self.path, "demo01")

    def test_demo(self):
        r = Reader(DEMO, "demo01")
        r.poll()
        result = r.session.snapshot(1700000000)
        a, b = result["逐轮"]
        self.assertEqual((result["当前轮"], a["状态"], b["状态"]), ("B", "已完成", "已中断"))
        self.assertIsNone(b["用量"])
        metrics = a["用量"]
        self.assertEqual((metrics["未缓存输入"], metrics["缓存命中"], metrics["总量"]),
                         (2416, "99.5%", 493797))
        p, q = result["额度"]
        self.assertEqual((p["窗口"], q["窗口"]), ("5 小时", "7 天"))
        self.assertEqual((p["状态"], q["状态"]), ("待刷新", "最近记录"))
        self.assertEqual(p["已用百分比"], 45)

    def test_duplicates_and_late(self):
        for record in [sample("a", 3), sample("b", 4), sample("b", 4), sample("a", 5)]:
            self.s.apply(record)
        result = self.s.snapshot(0)
        self.assertEqual(result["当前轮"], "b")
        self.assertEqual(result["累计"]["总量"], 9)
        self.assertEqual(result["累计来源"], "已观测")
        self.assertIsNone(result["累计"]["输入"])

    def test_cumulative(self):
        self.s.apply(sample("a", 5, 100))
        self.s.apply(sample("b", 10, 110))
        self.assertEqual(self.s.snapshot(0)["累计"]["总量"], 110)

    def test_missing_id(self):
        self.s.apply(event("task_started", "a"))
        self.s.apply(event("task_started", "b"))
        self.s.apply(event("task_complete"))
        self.assertEqual(self.s.ambiguous, 1)
        self.s.apply(event("turn_aborted", "b"))
        self.s.apply(event("task_complete"))
        self.assertEqual(self.s.turns["a"].status, "已完成")

    def test_invalid_metrics(self):
        for i, c in [(0, 0), (1, 2), (2, None), (True, 1), (-1, 0)]:
            m = Usage.parse({"input_tokens": i, "cached_input_tokens": c,
                             "output_tokens": 2}).metrics()
            self.assertIsNone(m["缓存命中"])
            if i != 0:
                self.assertIsNone(m["未缓存输入"])
        self.assertEqual(Usage(3, 0, 1, 7).metrics()["口径"], "口径变化")

    def test_partial_and_bad(self):
        data = json.dumps(sample("甲", 9), ensure_ascii=False).encode() + b"\n"
        split = data.index("甲".encode()) + 1
        self.path.write_bytes(b"bad\n[]\n\xff\n" + data[:split])
        self.r.poll()
        self.assertFalse(self.r.session.turns)
        self.assertEqual(self.r.bad, 3)
        with self.path.open("ab") as f:
            f.write(data[split:])
        self.assertEqual(self.r.poll(), len(data) - split)
        self.assertEqual(self.r.session.turns["甲"].usage.total, 9)
        self.assertEqual(self.r.poll(), 0)

    def test_truncate_replace(self):
        self.path.write_bytes(DEMO.read_bytes())
        self.r.poll()
        self.path.write_bytes(b"bad\n")
        self.r.poll()
        self.assertFalse(self.r.session.turns)
        other = self.path.with_suffix(".new")
        other.write_bytes(DEMO.read_bytes())
        other.replace(self.path)
        self.r.poll()
        self.assertEqual(self.r.bad, 0)
        self.assertEqual(self.r.session.current, "B")

    def test_mixed_session(self):
        foreign = sample("b", 10)
        foreign["payload"]["thread_id"] = "foreign"
        self.path.write_text(json.dumps(sample("a", 1)) + "\n" + json.dumps(foreign) + "\n")
        with self.assertRaises(ValueError):
            self.r.poll()
        self.assertFalse(self.r.session.turns)

    def test_legacy_and_privacy(self):
        self.s.apply(event("token_count") | {"message": "secret"})
        self.s.apply({"type": "response_item", "payload": {"text": "secret"}})
        self.assertNotIn("secret", repr(self.s))
        self.assertEqual(self.s.snapshot(0)["逐轮"], "无法按轮统计")
