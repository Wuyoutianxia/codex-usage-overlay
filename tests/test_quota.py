import unittest

from quota import Consumption
from usage import Limit, Usage, Session

ASTRA = "gpt-6.3-astra"
LUNA = "gpt-6-luna"


def sample(model, reset=100):
    s = Consumption({300: Limit(300, 20, reset)}, {300: Limit(300, 21, reset)})
    request = Usage(1000000, 500000, 100000, 1100000)
    s.record(model, request, request)
    s.pending = False
    return s


class QuotaTest(unittest.TestCase):
    def test_standard_breakdown(self):
        from quota import describe
        from usage import Turn
        turn = Turn()
        s = turn.consumption
        request = Usage(623808, 619904, 2565, 626373)
        s.record(ASTRA, request, request)
        text = describe(turn, [])
        for part in ("未缓存输入 0.7808", "输出 2.565", "缓存 6.19904", "9.54484 Credits"):
            self.assertIn(part, text)
        self.assertNotIn("账户实测", text)
        self.assertIn("模型估算", text)

    def test_cache_summary(self):
        s = Consumption()
        first = Usage(100, 50, 5, 105)
        s.record(ASTRA, first, first)
        s.record(ASTRA, first, first)
        s.record(LUNA, Usage(200, 100, 5, 205), Usage(300, 150, 10, 310))
        s.record(ASTRA, Usage(10, 0, 0, 10), Usage(310, 150, 10, 320))
        self.assertAlmostEqual(s.cache_cost, .000525)
        self.assertIn("命中 2/3 次", s.cache_summary(150))
        self.assertIn("未知", s.cache_summary(151))
        missing = sample("unknown")
        self.assertIn("命中 1/1 次", missing.cache_summary(500000))
        self.assertIn("未知 Credits", missing.cache_summary(500000))

    def test_separate_models(self):
        a, b = sample(ASTRA), sample(LUNA)
        self.assertAlmostEqual(a.costs[ASTRA], 205)
        self.assertAlmostEqual(b.costs[LUNA], 2.625)
        history = [sample(ASTRA) for _ in range(3)]
        self.assertIsNone(b.estimate(300, history))
        self.assertAlmostEqual(a.estimate(300, history), 1)
        self.assertIsNone(sample(ASTRA, 200).estimate(300, history))
        self.assertIsNone(a.estimate(10080, history))

    def test_mixed_duplicate_unknown(self):
        s = sample(ASTRA)
        usage = Usage(1000000, 500000, 100000, 1100000)
        total = Usage(2000000, 1000000, 200000, 2200000)
        s.record(LUNA, usage, total)
        s.record(LUNA, usage, total)
        self.assertEqual(sum(s.costs.values()), 207.625)
        self.assertIsNone(s.estimate(300, [sample(ASTRA) for _ in range(5)]))
        self.assertFalse(sample("unknown").valid)

    def test_snapshot_boundaries(self):
        session = Session("demo")
        def quota(percent, reset):
            session.apply({"type":"event_msg", "payload":{"type":"token_count",
                "rate_limits":{"primary":{"window_minutes":300, "used_percent":percent,
                                          "resets_at":reset}}}})
        quota(30, 100)
        session.apply({"type":"event_msg", "payload":{"type":"task_started","turn_id":"a"}})
        s = session.turns["a"].consumption
        self.assertIsNone(s.delta(300))
        quota(30, 100)
        self.assertEqual(s.delta(300), 0)
        quota(33, 100)
        self.assertEqual(s.delta(300), 3)
        quota(1, 200)
        self.assertIsNone(s.delta(300))
