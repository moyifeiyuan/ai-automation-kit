"""模型接口、用量收集与候选作业比较。"""

import json
import re
from dataclasses import dataclass, field
from http.client import HTTPException
from urllib import error, parse, request

# 名称、协议和根路径。模型 ID 由使用者按自己的服务填写。
PRESETS = {
    "DeepSeek": ("chat", "https://api.deepseek.com"),
    "Kimi": ("chat", "https://api.moonshot.cn/v1"),
    "Qwen · 通义千问": ("chat", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
    "OpenAI": ("chat", "https://api.openai.com/v1"),
    "Claude": ("messages", "https://api.anthropic.com/v1"),
    "Gemini": ("gemini", "https://generativelanguage.googleapis.com/v1beta"),
    "本地模型 · 兼容接口": ("chat", "http://127.0.0.1:11434/v1"),
    "自定义 · OpenAI 兼容": ("chat", ""),
    "自定义 · Messages": ("messages", ""),
    "自定义 · Gemini": ("gemini", ""),
}
MODELS = {
    "DeepSeek": ("deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"),
    "Kimi": ("kimi-k3.1-pro", "kimi-k2.6", "kimi-k2.5"),
    "Qwen · 通义千问": ("qwen-flash", "qwen-plus", "qwen-max"),
}
GOALS = ("优先稳妥", "减少操作", "优先小队")
FIELDS = (
    "members",
    "actions",
    "deploys",
    "manual",
    "retreats",
    "weak",
    "checks",
    "medics",
    "defenders",
    "reserves",
)
MAX_RESPONSE = 1024 * 1024


class AdvisorError(ValueError):
    pass


class Rejected(AdvisorError):
    """请求被服务端明确拒绝，释放预留。"""


@dataclass(frozen=True)
class Config:
    protocol: str
    base: str
    model: str
    key: str = field(repr=False)
    direct: bool = False
    meter: object = field(default=None, repr=False)

    def endpoint(self):
        if not re.fullmatch(r"[\w.:/+@-]{1,160}", self.model, re.ASCII):
            raise AdvisorError("请填写服务商提供的模型 ID，不要填显示名称。")
        if not self.base.isascii() or re.search(r"[\s\\?#@]", self.base):
            raise AdvisorError("请填纯 API 地址，不含空格、凭据、查询或片段。")
        try:
            url = parse.urlsplit(self.base)
            host, port = url.hostname, url.port
        except ValueError:
            raise AdvisorError("API 地址或端口有误。") from None
        if not host or port == 0 or url.scheme not in {"http", "https"}:
            raise AdvisorError("请填完整的 API 地址，包含 https://。")
        local = host in {"127.0.0.1", "localhost", "::1"}
        if not local and url.scheme != "https":
            raise AdvisorError("公网 API 需要 HTTPS。HTTP 只支持本机回环地址。")
        if (not local and not self.key) or (self.key and not re.fullmatch(r"[!-~]{1,2048}", self.key)):
            raise AdvisorError("请检查 API Key，远程服务需要密钥，密钥内不能有空格或换行。")
        if self.protocol == "gemini":
            if not re.fullmatch(r"[A-Za-z0-9_.-]+", self.model):
                raise AdvisorError("Gemini 请填不含 models/ 前缀的模型 ID。")
            suffix = "/models/" + self.model + ":generateContent"
        elif self.protocol == "messages":
            suffix = "/messages"
        elif self.protocol == "chat":
            suffix = "/chat/completions"
        else:
            raise AdvisorError("未知接口协议。")
        base = self.base.rstrip("/")
        if url.path in ("", "/") and not (host == "api.deepseek.com" and self.protocol == "chat"):
            base += "/v1beta" if self.protocol == "gemini" else "/v1"
        if ":generateContent" in url.path and not base.endswith(suffix):
            raise AdvisorError("请移除地址中的模型名，使用 Gemini 根地址。")
        return base if base.endswith(suffix) else base + suffix


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def beijing(host):
    return host == "dashscope.aliyuncs.com" or bool(re.fullmatch(
        r"[a-zA-Z0-9-]+\.cn-beijing\.maas\.aliyuncs\.com", host or ""))


class Instruction(str):
    """保留可读的提示文本，同时明确区分协议指令和不受信任的输入。"""
    def __new__(cls, system, user):
        obj = super().__new__(cls, system + "\n" + user)
        obj.system, obj.user = system, user
        return obj


def payload(cfg, prompt):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if cfg.protocol == "gemini":
        if cfg.key:
            headers["x-goog-api-key"] = cfg.key
        data = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}
    else:
        data = {"model": cfg.model, "messages": [{"role": "user", "content": prompt}]}
        if cfg.protocol == "messages":
            if cfg.key:
                headers["x-api-key"] = cfg.key
            headers["anthropic-version"] = "2023-06-01"
            data["max_tokens"] = 1024
        elif cfg.key:
            headers["Authorization"] = "Bearer " + cfg.key
    if (
        cfg.protocol == "chat"
        and parse.urlsplit(cfg.base).hostname == "api.moonshot.cn"
        and cfg.model == "kimi-k3.1-pro"
    ):
        data["reasoning_effort"] = "low"
    host = parse.urlsplit(cfg.base).hostname
    if cfg.protocol == "chat":
        if host == "api.deepseek.com" and cfg.model in MODELS["DeepSeek"]:
            data["thinking"] = {"type": "disabled"}
        if beijing(host) and cfg.model in ("qwen-flash", "qwen-plus"):
            data["enable_thinking"] = False
        cap = 1024 if host in ("api.openai.com", "api.moonshot.cn") else 512
        data["max_completion_tokens" if host == "api.openai.com" else "max_tokens"] = cap
    elif cfg.protocol == "gemini":
        data["generationConfig"] = {"maxOutputTokens": 1024}
    if isinstance(prompt, Instruction):
        if cfg.protocol == "gemini":
            data["systemInstruction"] = {"parts": [{"text": prompt.system}]}
            data["contents"][0]["parts"][0]["text"] = prompt.user
        else:
            data["messages"][0]["content"] = prompt.user
            if cfg.protocol == "messages":
                data["system"] = prompt.system
            else:
                data["messages"].insert(0, {"role": "system", "content": prompt.system})
        if data.get("thinking") == {"type": "disabled"} or data.get("enable_thinking") is False:
            data["max_tokens"] = 256
    elif prompt in ("连接测试，请只回复 OK。", "只回复 OK。") and (
            "thinking" in data or "enable_thinking" in data):
        data["max_tokens"] = 32
    return headers, json.dumps(data, ensure_ascii=False).encode("utf-8")


def answer(protocol, data):
    try:
        if protocol == "chat":
            text = data["choices"][0]["message"]["content"]
        elif protocol == "messages":
            text = "".join(b["text"] for b in data["content"] if b.get("type") == "text")
        else:
            parts = data["candidates"][0]["content"]["parts"]
            text = "".join(b["text"] for b in parts if "text" in b and not b.get("thought"))
        if not isinstance(text, str) or not text.strip():
            raise ValueError
        return text.strip()
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        raise AdvisorError("接口没有返回可读文本，请核对协议和模型名。") from None


def exchange(post, direct=False):
    try:
        # 不跟随重定向，错误响应和请求头也不写入日志。
        handlers = [NoRedirect]
        if direct or parse.urlsplit(post.full_url).hostname in {"localhost", "127.0.0.1", "::1"}:
            handlers.append(request.ProxyHandler({}))
        with request.build_opener(*handlers).open(post, timeout=90) as res:
            raw = res.read(MAX_RESPONSE + 1)
        if len(raw) > MAX_RESPONSE:
            raise AdvisorError("模型返回内容过长，请切换为简短文本模型。")
        return json.loads(raw)
    except error.HTTPError as exc:
        exc.close()
        reason = {
            400: "检查模型名和接口格式",
            401: "密钥无效",
            403: "服务拒绝访问",
            404: "核对接口路径和模型 ID",
            429: "额度不足或请求过快",
        }.get(exc.code, "未跟随跳转" if 300 <= exc.code < 400 else "请检查服务状态")
        failure = Rejected if exc.code in (400, 401, 403, 404, 429) else AdvisorError
        raise failure(f"HTTP {exc.code} · {reason}") from None
    except AdvisorError:
        raise
    except (OSError, HTTPException, ValueError, UnicodeError, RecursionError):
        raise AdvisorError("连接失败、超时或响应并非 JSON。请检查网络、地址和协议。") from None


def ask(cfg, prompt):
    dest = cfg.endpoint()
    headers, body = payload(cfg, prompt)
    def send():
        return exchange(request.Request(dest, data=body, headers=headers, method="POST"), cfg.direct)
    if cfg.meter:
        params = json.loads(body)
        limit = (params.get("max_tokens") or params.get("max_completion_tokens")
                 or params["generationConfig"]["maxOutputTokens"])
        data = cfg.meter.invoke(cfg, prompt, limit, send)
    else:
        data = send()
    text = answer(cfg.protocol, data)
    if cfg.key and len(cfg.key) >= 6 and cfg.key in text:
        raise AdvisorError("响应中包含密钥，已拒绝显示。请检查服务地址并更换密钥。")
    return text


def available(cfg):
    if cfg.protocol != "chat":
        raise AdvisorError("自动读取用于 OpenAI 兼容接口。当前协议请直接填写模型 ID。")
    api = Config("chat", cfg.base, "list", cfg.key).endpoint().removesuffix("/chat/completions")
    headers, _ = payload(cfg, "")
    data = exchange(request.Request(api + "/models", headers=headers), cfg.direct)
    if not isinstance(data, dict) or not isinstance(data.get("data"), list):
        raise AdvisorError("此地址未提供模型列表，请手动填写模型 ID。")
    ids = sorted(
        {
            item["id"]
            for item in data["data"]
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and re.fullmatch(r"[\w.:/+@-]{1,160}", item["id"], re.ASCII)
            and not (len(cfg.key) >= 6 and cfg.key in item["id"])
        }
    )
    if not ids:
        raise AdvisorError("列表为空，请手动填写可用模型。")
    return ids


def prompt_for(code, mode, goal, rows):
    if (
        not re.fullmatch(r"[A-Z0-9-]{1,24}", code)
        or mode not in {"Exercise", "Normal", "Raid", "Adverse", "Demo"}
        or goal not in GOALS
    ):
        raise AdvisorError("关卡、模式或目标无效。")
    if not 1 <= len(rows) <= 5:
        raise AdvisorError("请先准备 1 至 5 份候选。")
    options = []
    for i, row in enumerate(rows, 1):
        counts = {k: row["stats"][k] for k in FIELDS}
        if any(type(v) is not int or not 0 <= v <= 10000 for v in counts.values()):
            raise AdvisorError("候选统计有误。")
        options.append({"id": i, **counts})
    return (
        "请在已由本机初筛的明日方舟作业中选择一份。优先减少待核对项目和低练度干员，结合目标考虑操作量、治疗与阻挡。"
        "members 是总编队人数，actions 是动作数，deploys 是部署次数，manual 是显式开技能次数，retreats 是撤退次数，"
        "weak 是可能练度偏低的人数，checks 是技能或模组待核对数，medics 和 defenders 是医疗与重装人数，reserves 是额外后备人数。"
        "只依据给出的统计做相对比较，未提供地图、技能细节或胜率。仅输出一个 JSON 对象，"
        '格式为 {"choice":1,"reason":"简短中文理由","risk":"开战前应核对的一件事"}。choice 必须为候选 id 的整数，两个文本各限 120 字。\n'
        + json.dumps(
            {"stage": code, "mode": mode, "goal": goal, "candidates": options}, ensure_ascii=False
        )
    )


def decide(cfg, prompt, count):
    raw = ask(cfg, prompt)
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, flags=re.DOTALL | re.IGNORECASE)
    try:
        data = json.loads(fenced[1] if fenced else raw)
        if not isinstance(data, dict) or set(data) != {"choice", "reason", "risk"}:
            raise ValueError
        if type(data["choice"]) is not int or not 1 <= data["choice"] <= count:
            raise ValueError
        for key in ("reason", "risk"):
            s = data[key]
            if not isinstance(s, str) or not 1 <= len(s.strip()) <= 220 or not s.isprintable():
                raise ValueError
        return data["choice"] - 1, data["reason"], data["risk"]
    except (ValueError, TypeError, RecursionError):
        raise AdvisorError("模型没有按约定返回有效的候选编号和理由。未采用建议，可手动选作业。") from None
