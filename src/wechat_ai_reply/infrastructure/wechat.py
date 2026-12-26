from __future__ import annotations
"""微信接入适配器。

安全边界：只读消息，绝不发送；无 Hook/注入/解密。
- DemoAdapter: 模拟消息源（明确标注），供无微信环境演示与测试。
- WxautoAdapter: 可选依赖 wxauto（微信 3.9.x UIA 路线，已停维护），
  运行时检测：非 Windows / 未安装 / 微信未登录时明确报未连接。
  只调用只读 API（GetSessionList / GetAllMessage / GetListenMessage 若存在），
  本模块不调用任何 Send* 方法。
"""
import platform, threading, time
from abc import ABC, abstractmethod
from ..domain.models import Session, Message, now_iso

class AdapterStatus:
    DISCONNECTED = "未连接"; CONNECTING = "正在连接"; CONNECTED = "已连接"
    ERROR = "连接异常"; PAUSED = "已暂停"; DEMO = "演示模式（模拟消息）"

class WeChatAdapter(ABC):
    name = "base"
    @abstractmethod
    def connect(self) -> str: ...
    @abstractmethod
    def list_sessions(self) -> list[Session]: ...
    @abstractmethod
    def poll_new_messages(self) -> list[Message]: ...
    def disconnect(self): pass

class DemoAdapter(WeChatAdapter):
    """模拟消息源：内置两个会话，可手动注入消息。不是真实微信。"""
    name = "demo"
    def __init__(self):
        self._queue: list[Message] = []
        self._sessions = [Session(id="demo-alice", name="演示联系人 A（模拟）"),
                          Session(id="demo-group", name="演示群聊（模拟）", session_type="group")]
        self._lock = threading.Lock()
    def connect(self) -> str:
        return AdapterStatus.DEMO
    def list_sessions(self) -> list[Session]:
        return list(self._sessions)
    def inject(self, session_id: str, sender: str, content: str):
        with self._lock:
            self._queue.append(Message(session_id=session_id, sender=sender, content=content))
    def poll_new_messages(self) -> list[Message]:
        with self._lock:
            out, self._queue = self._queue, []
            return out

class WxautoAdapter(WeChatAdapter):
    name = "wxauto"
    def __init__(self):
        self._wx = None
        self.status = AdapterStatus.DISCONNECTED
        self.detail = ""
        self._seen_sessions: dict[str, Session] = {}

    def connect(self) -> str:
        if platform.system() != "Windows":
            self.status, self.detail = AdapterStatus.DISCONNECTED, "非 Windows 环境，wxauto 不可用"
            return self.status
        try:
            import wxauto  # 可选依赖(经典包已从 PyPI 下架)
        except ImportError:
            try:
                import wxautoz as wxauto  # 社区接棒叉: API 与经典版兼容, 支持微信 3.9.8+
            except ImportError:
                self.status, self.detail = AdapterStatus.DISCONNECTED, "未安装 wxauto/wxautoz（可选依赖），微信未连接"
                return self.status
        try:
            self.status = AdapterStatus.CONNECTING
            self._wx = wxauto.WeChat()
            self.status, self.detail = AdapterStatus.CONNECTED, "wxauto 已连接（微信 3.9.x）"
        except Exception as e:
            self.status, self.detail = AdapterStatus.ERROR, f"微信未登录或版本不兼容: {type(e).__name__}"
        return self.status

    def list_sessions(self) -> list[Session]:
        if not self._wx:
            return []
        out = []
        try:
            for name in self._wx.GetSessionList() or []:
                sid = f"wx:{name}"
                s = Session(id=sid, name=str(name))
                self._seen_sessions[sid] = s
                out.append(s)
        except Exception:
            self.status = AdapterStatus.ERROR
        return out

    def poll_new_messages(self) -> list[Message]:
        """只读轮询监听会话的新消息（wxauto GetListenMessage 若可用）。
        未授权会话的过滤在 MessageCoordinator 做，这里不发送任何消息。"""
        if not self._wx or not hasattr(self._wx, "GetListenMessage"):
            return []
        out = []
        try:
            data = self._wx.GetListenMessage() or {}
            items = data.items() if isinstance(data, dict) else []
            for chat, msgs in items:
                name = getattr(chat, "who", str(chat))
                for m in msgs or []:
                    content = getattr(m, "content", "") or ""
                    sender = getattr(m, "sender", name)
                    mtype = getattr(m, "type", "text")
                    if content:
                        out.append(Message(session_id=f"wx:{name}", sender=str(sender),
                                           content=str(content),
                                           message_type="text" if mtype in ("text", "friend", "self") else str(mtype),
                                           direction="outgoing" if mtype == "self" else "incoming",
                                           timestamp=now_iso()))
        except Exception:
            self.status = AdapterStatus.ERROR
        return out

    def disconnect(self):
        self._wx = None
        self.status = AdapterStatus.DISCONNECTED
