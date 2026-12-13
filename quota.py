"""Standard-speed individual rates, credits per million tokens.
https://learn.chatgpt.com/docs/pricing?codex-pricing-plans=individual
"""
from dataclasses import dataclass, field

RATES = {
    "gpt-6.3-astra": (200, 10, 1000),
    "gpt-6.2-astra": (200, 10, 1000),
    "gpt-6-astra": (250, 25, 1250),
    "gpt-6.2-sol": (50, 2.5, 250),
    "gpt-6.1-sol": (50, 2.5, 250),
    "gpt-6.1-terra": (25, 1.25, 125),
    "gpt-6-sol": (50, 5, 250),
    "gpt-6-luna": (2.5, .25, 12.5),
    "gpt-5.6-luna": (5, .5, 30),
}


@dataclass
class Consumption:
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    costs: dict = field(default_factory=dict)
    tokens: int = 0
    requests: int = 0
    hits: int = 0
    cached: int = 0
    cache_cost: float = 0
    input_cost: float = 0
    output_cost: float = 0
    complete: bool = True
    valid: bool = True
    pending: bool = False

    def record(self, model, request, cumulative):
        if cumulative.total is not None and cumulative.total == self.tokens:
            return
        self.pending = True
        if request is None:
            self.complete = False
            self.valid = False
            return
        i, c, o = request.inputs, request.cached, request.outputs
        if None in (i, c, o) or request.total != i + o or self.tokens + i + o != cumulative.total:
            self.complete = False
            self.valid = False
            return
        self.tokens += i + o
        self.requests += 1
        self.hits += int(c > 0)
        self.cached += c
        if not isinstance(model, str) or model not in RATES:
            self.valid = False
            return
        a, b, d = RATES[model]
        self.cache_cost += c * b / 1_000_000
        self.input_cost += (i - c) * a / 1_000_000
        self.output_cost += o * d / 1_000_000
        cost = ((i - c) * a + c * b + o * d) / 1_000_000
        self.costs[model] = self.costs.get(model, 0) + cost

    def cache_summary(self, cached):
        amount = "未知" if cached is None else f"{cached:,}"
        matched = self.complete and self.requests and self.cached == cached
        hits = f"{self.hits}/{self.requests} 次" if matched else "未知"
        cost = f"≈{self.cache_cost:.4g}" if matched and self.valid else "未知"
        return f"上轮缓存 {amount}    命中 {hits}    {cost} Credits"

    def delta(self, minutes):
        a, b = self.before.get(minutes), self.after.get(minutes)
        if not a or not b or a.reset is None or a.reset != b.reset:
            return None
        if a.percent is None or b.percent is None or b.percent < a.percent:
            return None
        return b.percent - a.percent

    def estimate(self, minutes, history):
        if not self.valid or not self.costs:
            return None
        result = 0
        for model, cost in self.costs.items():
            samples = [s for s in history if s.valid and not s.pending and
                       s.costs.keys() == {model} and s.delta(minutes) is not None and
                       minutes in self.before and s.before[minutes].reset == self.before[minutes].reset]
            spent = sum(s.costs[model] for s in samples)
            points = sum(s.delta(minutes) for s in samples)
            if len(samples) < 3 or not spent or points < 2:
                return None
            result += cost * points / spent
        return result


def spending_alert(turn):
    """One actionable hint, based on estimated standard Credits."""
    if not turn or not turn.usage:
        return None
    c, u = turn.consumption, turn.usage
    if not c.valid or not c.costs:
        return None
    total = sum(c.costs.values())
    share = c.cache_cost / total if total else 0
    average = c.cache_cost / max(1, c.requests)
    if average >= 5 or (average >= 2 and share >= .50):
        red = average >= 8 or (average >= 4 and share >= .65)
        return (2 if red else 1, "缓存",
                f"每次缓存约 {average:.3g} Credits，占本轮费用 {share:.0%} · 精简长上下文")
    if c.requests >= 3 and (u.inputs or 0) >= 50000 and u.cached is not None:
        hit = u.cached / u.inputs
        if hit < .80 and c.input_cost >= 2:
            return (2 if hit < .50 and c.input_cost >= 4 else 1, "命中",
                    f"缓存命中仅 {hit:.1%} · 精简长输入，复用稳定上下文")
    if total >= 8:
        if c.requests > 1 and c.cache_cost >= max(c.input_cost, c.output_cost):
            return (2 if total >= 15 else 1, "消费",
                    f"{c.requests} 次请求累计缓存费 {c.cache_cost:.3g} Credits · 可合并独立查询")
        tip = "缩短输出，按需展开" if c.output_cost >= c.input_cost else "仅提供相关片段"
        return (2 if total >= 15 else 1, "消费", f"本轮约 {total:.3g} Credits · {tip}")
    return None


def describe(turn, history):
    usage = turn.consumption
    models = " + ".join(k.removeprefix("gpt-") for k in usage.costs)
    known = usage.valid and bool(models)
    def amount(value):
        return f"{value:.6g}" if known else "未知"

    lines = [f"本轮 {models if known else '模型待核对'}    标准估算 {amount(sum(usage.costs.values()))} Credits",
             f"未缓存输入 {amount(usage.input_cost)}    输出 {amount(usage.output_cost)}    缓存 {amount(usage.cache_cost)}"]
    estimates = []
    for minutes, label in ((300, "5h"), (10080, "7d")):
        estimate = usage.estimate(minutes, history)
        predicted = ("样本不足" if known else "未知") if estimate is None else f"≈{estimate:.3g}"
        estimates.append(f"{label} {predicted}")
    lines.append("模型估算（百分点）  " + "    ".join(estimates))
    return "\n".join(lines)
