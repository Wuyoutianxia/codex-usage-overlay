"""Single-session aggregation. Keep only identifiers, counters and quota fields."""
from dataclasses import dataclass, field
from quota import Consumption
from datetime import datetime
from math import isfinite


def count(value):
    return value if type(value) is int and value >= 0 else None


def identifier(value):
    return value if isinstance(value, str) and value.strip() else None


@dataclass(frozen=True)
class Usage:
    inputs: int | None
    cached: int | None
    outputs: int | None
    total: int | None

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict):
            return None
        values = [count(data.get(k)) for k in (
            "input_tokens", "cached_input_tokens", "output_tokens", "total_tokens")]
        if all(v is None for v in values):
            return None
        if values[0] is not None and values[1] is not None and values[1] > values[0]:
            values[1] = None
        return cls(*values)

    def metrics(self):
        i, c, o, t = self.inputs, self.cached, self.outputs, self.total
        return {
            "输入": i, "缓存输入": c, "输出": o, "总量": t,
            "未缓存输入": i - c if None not in (i, c) else None,
            "缓存命中": f"{c / i:.1%}" if i and c is not None else None,
            "口径": None if None in (i, o, t) else (
                "一致" if t == i + o else "口径变化"),
        }


def observed(samples):
    if not samples:
        return None

    def summed(name):
        values = [getattr(s, name) for s in samples]
        return sum(values) if None not in values else None

    return Usage(*(summed(k) for k in ("inputs", "cached", "outputs", "total")))


@dataclass(frozen=True)
class Limit:
    minutes: int | None
    percent: float | None
    reset: int | None

    @classmethod
    def parse(cls, data):
        p = data.get("used_percent")
        if type(p) not in (int, float) or not 0 <= p <= 100 or not isfinite(p):
            p = None
        return cls(count(data.get("window_minutes")) or None, p, count(data.get("resets_at")))

    def metrics(self, now):
        m = self.minutes
        label = None
        if m:
            for divisor, unit in ((1440, "天"), (60, "小时"), (1, "分钟")):
                if m % divisor == 0:
                    label = f"{m // divisor} {unit}"
                    break
        reset = None
        if self.reset is not None:
            try:
                reset = datetime.fromtimestamp(self.reset).astimezone().isoformat()
            except (OverflowError, OSError, ValueError):
                pass
        return {"窗口": label, "已用百分比": self.percent, "本地重置时间": reset,
                "状态": None if self.reset is None else ("待刷新" if now >= self.reset else "最近记录")}


@dataclass
class Turn:
    consumption: Consumption = field(default_factory=Consumption)
    status: str = "未知"
    usage: Usage | None = None
    started: str | None = None


@dataclass
class Session:
    thread_id: str
    turns: dict[str, Turn] = field(default_factory=dict)
    current: str | None = None
    cumulative: Usage | None = None
    limits: dict[str, Limit] = field(default_factory=dict)
    ambiguous: int = 0
    verified: bool = False
    updated: str | None = None
    quota_updated: str | None = None

    def apply(self, record):
        kind = record.get("type")
        p = record.get("payload")
        if not isinstance(p, dict):
            return
        if kind == "session_meta" and "id" in p and p["id"] != self.thread_id:
            raise ValueError("会话不匹配")
        if kind not in ("event_msg", "token_usage_record"):
            return
        if "thread_id" in p and p["thread_id"] != self.thread_id:
            raise ValueError("会话不匹配")
        tid = identifier(p.get("turn_id"))
        stamp = identifier(record.get("timestamp"))
        if kind == "token_usage_record":
            if p.get("thread_id") != self.thread_id:
                return
            self.verified = True
            self.cumulative = Usage.parse(p.get("thread_token_usage")) or self.cumulative
            sample = Usage.parse(p.get("turn_token_usage"))
            if tid and sample:
                if tid not in self.turns:
                    self.current = tid
                turn = self.turns.setdefault(tid, Turn())
                turn.started = turn.started or stamp
                turn.consumption.record(p.get("model"), Usage.parse(p.get("usage")), sample)
                turn.usage = sample
                if tid == self.current:
                    self.updated = stamp
            return
        if kind != "event_msg":
            return
        event = p.get("type")
        if event == "token_count":
            limits = p.get("rate_limits")
            if isinstance(limits, dict):
                self.quota_updated = stamp
                self.limits = {k: Limit.parse(limits[k]) for k in ("primary", "secondary")
                               if isinstance(limits.get(k), dict)}
                turn = self.turns.get(self.current)
                if turn and (turn.status == "进行中" or turn.consumption.pending):
                    turn.consumption.after = {v.minutes: v for v in self.limits.values()}
                    turn.consumption.pending = False
        elif event == "task_started" and tid:
            self.updated = None
            self.current = tid
            turn = self.turns.setdefault(tid, Turn())
            turn.status = "进行中"
            turn.started = turn.started or stamp
            turn.consumption.before = {v.minutes: v for v in self.limits.values()}
        elif event in ("task_complete", "turn_aborted"):
            if not tid:
                active = [k for k, t in self.turns.items() if t.status == "进行中"]
                if len(active) != 1:
                    self.ambiguous += 1
                    return
                tid = active[0]
            if tid not in self.turns:
                self.current = tid
            self.turns.setdefault(tid, Turn()).status = (
                "已完成" if event == "task_complete" else "已中断")

    def snapshot(self, now):
        samples = [t.usage for t in self.turns.values() if t.usage]
        total = self.cumulative or observed(samples)
        return {
            "绑定": self.thread_id[-6:], "当前轮": self.current,
            "逐轮": [{"轮次": k, "状态": t.status,
                    "用量": t.usage.metrics() if t.usage else None}
                   for k, t in self.turns.items()] if self.turns else "无法按轮统计",
            "累计来源": "会话快照" if self.cumulative else ("已观测" if samples else None),
            "累计": total.metrics() if total else None,
            "额度": [v.metrics(now) for v in self.limits.values()] or None,
            "无法归属的结束事件": self.ambiguous,
        }
