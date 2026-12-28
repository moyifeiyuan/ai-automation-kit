"""桌面模型用量。每天按本机时间汇总，金额单位为十亿分之一元。"""
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import ark_advisor as ai

UNIT = 1_000_000_000
DEFAULT_LIMIT = 20_000


def counts(data):
    """返回输入、输出、缓存命中、思考。后两项是子集。"""
    def valid(n):
        return type(n) is int and 0 <= n <= 100_000_000

    try:
        u = data.get("usage") or data.get("usageMetadata") or {}
        if "prompt_tokens" in u:
            i, o = u["prompt_tokens"], u["completion_tokens"]
            cached = u.get("prompt_cache_hit_tokens", (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0))
            thinking = (u.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)
            total = u.get("total_tokens", i + o)
        elif "input_tokens" in u:
            cached = u.get("cache_read_input_tokens", 0)
            i = u["input_tokens"] + cached + u.get("cache_creation_input_tokens", 0)
            o, thinking = u["output_tokens"], 0
            total = i + o
        else:
            i, total = u["promptTokenCount"], u["totalTokenCount"]
            o = total - i
            cached, thinking = u.get("cachedContentTokenCount", 0), u.get("thoughtsTokenCount", 0)
        if (all(valid(n) for n in (i, o, cached, thinking, total)) and i > 0 and
                cached <= i and total == i + o and thinking <= o):
            return i, o, cached, thinking
    except (TypeError, ValueError, AttributeError, KeyError):
        pass
    return None


def price_id(cfg):
    return hashlib.sha256(json.dumps([cfg.protocol, cfg.base.rstrip("/"), cfg.model]).encode()).hexdigest()


def peak_time():
    now = datetime.now(timezone(timedelta(hours=8)))
    return now.weekday() < 5 and (9 <= now.hour < 12 or 14 <= now.hour < 18)


def rates(cfg, state, reserve=False):
    # 毫元 / 百万 Token。自填单价优先，仅匹配该地址、协议及模型。
    override = state.get("prices", {}).get(price_id(cfg))
    if override:
        return override
    host = urlsplit(cfg.base).hostname
    if cfg.protocol == "chat" and host == "api.deepseek.com" and cfg.model in ai.MODELS["DeepSeek"]:
        base = (4500, 13500, 150) if cfg.model == "deepseek-v4-pro" else (1000, 4000, 20)
        scale = 2 if reserve or peak_time() else 1
        return [n * scale for n in base]
    if cfg.protocol == "chat" and ai.beijing(host):
        return {"qwen-plus": [800, 2000, 800], "qwen-flash": [150, 1500, 150]}.get(cfg.model)
    return None


def cost(values, prices):
    i, o, hit, _ = values
    return (i - hit) * prices[0] + o * prices[1] + hit * prices[2]


def today():
    return datetime.now().date().isoformat()


def blank():
    return dict(tokens=0, amount=0, unknown=0, estimated=0, calls=0, day=today(), values=[0]*4)


def amount(row):
    if row.get("unknown"):
        return "含未定价" if row["amount"] else "待定价"
    return "约 ¥" + format(row["amount"]/UNIT, ".7f").rstrip("0").rstrip(".")


class Meter:
    def __init__(self, folder):
        self.file = Path(folder) / "usage.json"
        self.local = False

    def read(self):
        try:
            if not self.file.exists():
                return dict(limit=DEFAULT_LIMIT, cap=0, prices={}, **blank())
            data = json.loads(self.file.read_text("utf-8"))
            if not isinstance(data["prices"], dict) or not isinstance(data["day"], str):
                raise ValueError
            if any(type(data[k]) is not int or data[k] < 0 for k in
                   ("tokens", "amount", "unknown", "estimated", "calls", "limit", "cap")):
                raise ValueError
            if data["day"] != today():
                data.update(blank(), last=None)
            return data
        except (OSError, TypeError, KeyError, ValueError) as e:
            raise ai.AdvisorError("用量记录读取失败，已暂停模型请求。请检查本机 usage.json。") from e

    @contextmanager
    def guard(self):
        # 同一用户的窗口共用一把锁；停止等待后后台请求仍受预算约束。
        try:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            with self.file.with_suffix(".lock").open("a+b") as lock:
                if os.name == "nt":
                    import msvcrt
                    lock.seek(0)
                    msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                yield
        except OSError as e:
            raise ai.AdvisorError("用量文件正忙或不可写，请等待上次请求结束并检查目录权限。") from e

    def write(self, state):
        staging = self.file.with_suffix(".tmp")
        staging.write_text(json.dumps(state), encoding="utf8")
        os.replace(staging, self.file)

    def configure(self, cfg, limit, cap, prices):
        if not 0 <= limit <= 100_000_000 or not 0 <= cap <= UNIT * 100_000:
            raise ValueError("请核对每日限额，不能为负。")
        with self.guard():
            data = self.read()
            data.update(limit=limit, cap=cap)
            if prices is None:
                data["prices"].pop(price_id(cfg), None)
            else:
                if not cfg.base or not cfg.model or len(prices) != 3 or any(
                        type(n) is not int or n < 0 or n > 100_000_000 for n in prices):
                    raise ValueError("请核对模型、接口地址及每百万 Token 单价。")
                if prices[2] > prices[0]:
                    raise ValueError("缓存单价不能高于输入单价。")
                data["prices"][price_id(cfg)] = prices
            self.write(data)

    def invoke(self, cfg, prompt, maximum, send):
        with self.guard():
            state = self.read()
            price = rates(cfg, state)
            # 用字节数加报文余量预留输入，限制输出。超时/缺 usage 保留预留值。
            reserve = (len(prompt.encode("utf8")) + 64, maximum, 0, 0)
            if state["limit"] and state["tokens"] + sum(reserve) > state["limit"]:
                raise ai.AdvisorError(f"今日 Token 余量不足以预留 {sum(reserve)}，未发送。可在「用量与预算」调整。")
            if state["cap"]:
                if price is None or state["unknown"]:
                    raise ai.AdvisorError("已启用金额上限，当前模型或今日已有用量未定价。请核对单价或仅用 Token 限额。")
                if state["amount"] + cost(reserve, rates(cfg, state, True)) > state["cap"]:
                    raise ai.AdvisorError("今日金额预算不足以预留本次调用，未发送。可在「用量与预算」调整。")

            def book(values, estimated):
                i, o, hit, thinking = values
                charge = cost(values, rates(cfg, state, True) if estimated else price) if price else 0
                last = dict(tokens=i+o, values=values, amount=charge, unknown=int(price is None),
                            estimated=int(estimated))
                record = dict(state, calls=state["calls"]+1, last=last,
                              values=[x+y for x, y in zip(state["values"], values)])
                for k in ("tokens", "amount", "unknown", "estimated"):
                    record[k] += last[k]
                self.write(record)
                self.local = False

            book(reserve, True)
            try:
                data = send()
            except ai.Rejected:
                self.write(state)
                raise
            actual = counts(data)
            if actual is not None:
                book(actual, False)
            return data
