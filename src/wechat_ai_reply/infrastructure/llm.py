from __future__ import annotations
import json, logging, re
from dataclasses import dataclass
from ..domain.models import ReplyRequest, STYLES
log = logging.getLogger(__name__)

@dataclass
class ModelConfig:
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    timeout: float = 60.0
    temperature: float = 0.7
    max_tokens: int = 800

class LLMError(Exception): pass

def build_prompt(req: ReplyRequest) -> list[dict]:
    p = req.user_preferences or {}
    ctx = "\n".join(
        f"{'我' if m.direction=='outgoing' else m.sender}: {m.content}" for m in req.recent_messages)
    system = (
        "你是中文聊天回复建议助手。根据上下文提出回复建议，不要编造用户经历、事实或承诺，"
        "不要擅自代替用户作决定，不要暴露推理过程，不要机械重复对方原话，"
        "对不明确的信息不要擅自补充事实，敏感或高风险请求谨慎表达。"
        f"语言:{p.get('language','zh-CN')} 长度:{p.get('length','medium')} "
        f"幽默程度(0-3):{p.get('humor',1)} 表情程度(0-3):{p.get('emoji',0)} "
        f"主动提问:{p.get('ask_questions',False)} 避免承诺具体时间:{p.get('avoid_time_commitments',True)} "
        f"避免过度热情:{p.get('avoid_overenthusiasm',True)} 避免过于正式:{p.get('avoid_formality',True)}。"
        '只输出 JSON: {"replies":[{"style":"natural","text":"..."},'
        '{"style":"polite","text":"..."},{"style":"concise","text":"..."}]}，'
        "三条必须是明显不同的表达策略，不要只替换几个词。")
    user = f"会话类型:{req.conversation_type}\n最近对话:\n{ctx}"
    if req.custom_instruction:
        user += f"\n本次调整指令（仅本次）:{req.custom_instruction}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]

def parse_replies(text: str) -> list[tuple[str, str]]:
    """Validate structured output. Raises LLMError on any violation."""
    if not text or not text.strip():
        raise LLMError("模型返回为空")
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise LLMError("模型返回不是 JSON")
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError as e:
        raise LLMError(f"JSON 解析失败: {e}") from e
    replies = data.get("replies")
    if not isinstance(replies, list) or len(replies) != 3:
        raise LLMError("回复数量必须为 3")
    expected = [s for s, _ in STYLES]
    out = []
    for r in replies:
        if not isinstance(r, dict):
            raise LLMError("回复条目格式错误")
        style, txt = r.get("style"), (r.get("text") or "").strip()
        if style not in expected:
            raise LLMError(f"未知风格: {style}")
        if not txt:
            raise LLMError("回复文本为空")
        if len(txt) > 1000:
            raise LLMError("回复文本过长")
        out.append((style, txt))
    if {s for s, _ in out} != set(expected):
        raise LLMError("三种风格必须各一条")
    order = {s: i for i, s in enumerate(expected)}
    return sorted(out, key=lambda x: order[x[0]])

class OpenAICompatibleProvider:
    """用 httpx 直连 OpenAI-compatible /chat/completions（不依赖 openai SDK，
    减少打包体积；接口与 SDK 等价）。API Key 只进 Authorization 头，不进日志。"""
    def __init__(self, config: ModelConfig, api_key: str | None, transport=None):
        self.config = config
        self._api_key = api_key
        self._transport = transport  # tests inject httpx.MockTransport

    def _post(self, payload: dict) -> str:
        import httpx
        if not self._api_key:
            raise LLMError("未配置 API Key")
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        try:
            with httpx.Client(timeout=self.config.timeout, transport=self._transport) as c:
                r = c.post(url, json=payload,
                           headers={"Authorization": f"Bearer {self._api_key}"})
                r.raise_for_status()
                data = r.json()
        except Exception as e:
            raise LLMError(f"模型请求失败: {type(e).__name__}: {e}") from e
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError("模型响应结构异常") from e

    def generate_replies(self, req: ReplyRequest, max_repair: int = 2) -> list[tuple[str, str]]:
        messages = build_prompt(req)
        last_err = None
        for attempt in range(max_repair + 1):
            content = self._post({"model": self.config.model, "messages": messages,
                                  "temperature": self.config.temperature,
                                  "max_tokens": self.config.max_tokens})
            try:
                return parse_replies(content)
            except LLMError as e:
                last_err = e
                log.warning("AI output invalid (attempt %d): %s", attempt + 1, e)
                messages = messages + [
                    {"role": "assistant", "content": content[:2000]},
                    {"role": "user", "content": f"上次输出不合格（{e}）。请严格只输出规定的 JSON，三条风格 natural/polite/concise 各一条。"}]
        raise LLMError(f"模型输出多次校验失败: {last_err}")

    def test_connection(self) -> str:
        content = self._post({"model": self.config.model,
                              "messages": [{"role": "user", "content": "回复 OK"}],
                              "max_tokens": 5, "temperature": 0})
        return f"连接成功，模型 {self.config.model} 有响应（{len(content)} 字符）"

class LocalDemoProvider:
    """无 API Key 时的本地演示生成器：模板化建议，明确标注演示，不冒充 AI。"""
    def generate_replies(self, req: ReplyRequest, max_repair: int = 2):
        last = req.recent_messages[-1].content if req.recent_messages else ""
        extra = f"（按你的指令调整：{req.custom_instruction}）" if req.custom_instruction else ""
        return [("natural", f"收到啦，关于「{last[:30]}」我想想，晚点细聊{extra}"),
                ("polite", f"谢谢你告诉我，我了解了。关于这件事我确认一下再回复你。{extra}"),
                ("concise", f"好的，收到。{extra}")]
    def test_connection(self) -> str:
        return "本地演示模式（未配置真实模型）"
