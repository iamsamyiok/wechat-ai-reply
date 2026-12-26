from __future__ import annotations
import threading, time
from dataclasses import dataclass, field
from ..domain.models import Message, ReplyRequest, ReplySuggestion, GenerationTask, now_iso
from ..domain.states import SessionState, EditGuard
from ..infrastructure.database import Repository
from ..infrastructure.llm import LLMError

SUPPORTED_TYPES = {"text"}

@dataclass
class SessionRuntime:
    state: SessionState = SessionState.IDLE
    guard: EditGuard = field(default_factory=EditGuard)
    current_generation_id: str | None = None
    pending_count: int = 0
    suggestions: list = field(default_factory=list)
    last_error: str | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)

class MessageCoordinator:
    """授权检查 -> 去重 -> 类型过滤 -> 连续消息合并。"""
    def __init__(self, repo: Repository, merge_wait: float = 1.2, max_merge_wait: float = 4.0):
        self.repo = repo
        self.merge_wait = merge_wait
        self.max_merge_wait = max_merge_wait
        self._buffers: dict[str, list[Message]] = {}
        self._first_at: dict[str, float] = {}
        self._last_at: dict[str, float] = {}
        self.paused = False
        self.stats = {"unauthorized": 0, "duplicate": 0, "filtered": 0, "accepted": 0}

    def ingest(self, msg: Message, now: float | None = None) -> str:
        now = time.monotonic() if now is None else now
        if self.paused:
            return "paused"
        session = self.repo.get_session(msg.session_id)
        if session is None or not session.authorized:
            self.stats["unauthorized"] += 1
            return "unauthorized"
        if msg.message_type not in SUPPORTED_TYPES or msg.direction != "incoming":
            self.stats["filtered"] += 1
            return "filtered"
        if not self.repo.add_message(msg):
            self.stats["duplicate"] += 1
            return "duplicate"
        self.stats["accepted"] += 1
        buf = self._buffers.setdefault(msg.session_id, [])
        if not buf:
            self._first_at[msg.session_id] = now
        buf.append(msg)
        self._last_at[msg.session_id] = now
        return "buffered"

    def flush_due(self, now: float | None = None, force: bool = False) -> list[tuple[str, list[Message]]]:
        """返回可触发的 (session_id, 合并消息列表)。合并等待 merge_wait，
        但从首条起不超过 max_merge_wait。"""
        now = time.monotonic() if now is None else now
        out = []
        for sid, buf in list(self._buffers.items()):
            if not buf:
                continue
            due = force or (now - self._last_at[sid] >= self.merge_wait) \
                or (now - self._first_at[sid] >= self.max_merge_wait)
            if due:
                out.append((sid, list(buf)))
                self._buffers[sid] = []
        return out

    def pending_count(self, sid: str) -> int:
        return len(self._buffers.get(sid, []))

class ReplyCoordinator:
    """会话级隔离生成：同会话串行、跨会话并行；generation_id 过期丢弃；
    编辑保护由 SessionRuntime.guard 决定结果应用或排队。"""
    def __init__(self, repo: Repository, provider):
        self.repo = repo
        self.provider = provider
        self.runtimes: dict[str, SessionRuntime] = {}
        self._gen_counter: dict[str, int] = {}
        self._lock = threading.Lock()

    def runtime(self, sid: str) -> SessionRuntime:
        with self._lock:
            return self.runtimes.setdefault(sid, SessionRuntime())

    def _next_generation(self, sid: str) -> str:
        with self._lock:
            n = self._gen_counter.get(sid, 0) + 1
            self._gen_counter[sid] = n
            return f"{sid}#{n}"

    def generate(self, session_id: str, trigger: Message,
                 custom_instruction: str | None = None) -> dict:
        """同步生成（GUI 层放 QThreadPool 调用）。返回结果 dict:
        {status: completed|failed|stale|queued, suggestions, generation_id, error}"""
        rt = self.runtime(session_id)
        generation_id = self._next_generation(session_id)
        rt.current_generation_id = generation_id
        session = self.repo.get_session(session_id)
        task = GenerationTask(session_id=session_id, trigger_message_id=trigger.id,
                              generation_id=generation_id, status="running")
        self.repo.add_task(task)
        rt.state = SessionState.GENERATING
        context = self.repo.recent_messages(session_id, limit=20)
        req = ReplyRequest(session_id=session_id, trigger_message_id=trigger.id,
                           generation_id=generation_id,
                           conversation_type=session.session_type if session else "private",
                           recent_messages=context,
                           user_preferences=self.repo.load_preferences().to_dict(),
                           custom_instruction=custom_instruction)
        try:
            pairs = self.provider.generate_replies(req)
        except LLMError as e:
            task.status, task.error_message, task.completed_at = "failed", str(e), now_iso()
            self.repo.update_task(task)
            rt.state, rt.last_error = SessionState.GENERATION_FAILED, str(e)
            return {"status": "failed", "error": str(e), "generation_id": generation_id,
                    "suggestions": []}
        # 过期检查：生成期间已有更新一轮 -> 丢弃
        if rt.current_generation_id != generation_id:
            task.status, task.completed_at = "stale", now_iso()
            self.repo.update_task(task)
            return {"status": "stale", "generation_id": generation_id, "suggestions": []}
        sugg = [ReplySuggestion(session_id=session_id, trigger_message_id=trigger.id,
                                generation_id=generation_id, style=style, original_text=text)
                for style, text in pairs]
        self.repo.add_suggestions(sugg)
        task.status, task.completed_at = "completed", now_iso()
        self.repo.update_task(task)
        applied = rt.guard.apply_result(sugg)
        if applied == "applied":
            rt.suggestions = sugg
            rt.state = SessionState.GENERATION_COMPLETED
        else:
            rt.pending_count += 1
        return {"status": "completed" if applied == "applied" else "queued",
                "generation_id": generation_id, "suggestions": sugg}
