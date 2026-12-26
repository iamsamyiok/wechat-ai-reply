from __future__ import annotations
import logging, os, sys, time
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QRunnable, QThreadPool, Signal, QObject
from PySide6.QtGui import QIcon, QPixmap, QColor, QAction, QShortcut, QKeySequence
from PySide6.QtWidgets import QApplication, QSystemTrayIcon, QMenu, QMessageBox
from ..domain.models import Message
from ..infrastructure.database import Repository
from ..infrastructure.credentials import CredentialStore
from ..infrastructure.llm import ModelConfig, OpenAICompatibleProvider, LocalDemoProvider, LLMError
from ..infrastructure import embedded
from ..infrastructure.wechat import DemoAdapter, WxautoAdapter, AdapterStatus
from ..application.coordinator import MessageCoordinator, ReplyCoordinator
from .main_window import MainWindow
from .reply_window import ReplyWindow
log = logging.getLogger(__name__)

def data_dir() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".local" / "share")
    d = Path(base) / "WeChatAIReplyAssistant"
    d.mkdir(parents=True, exist_ok=True)
    return d

class _Signals(QObject):
    done = Signal(object)

class _Worker(QRunnable):
    def __init__(self, fn):
        super().__init__(); self.fn = fn; self.signals = _Signals()
    def run(self):
        try: result = self.fn()
        except Exception as e: result = {"status": "failed", "error": str(e), "suggestions": []}
        self.signals.done.emit(result)

def _tray_icon(color: str) -> QIcon:
    pm = QPixmap(32, 32); pm.fill(QColor(color)); return QIcon(pm)

class App:
    def __init__(self, demo: bool = False):
        self.qt = QApplication.instance() or QApplication(sys.argv)
        self.qt.setQuitOnLastWindowClosed(False)
        self.dir = data_dir()
        self.repo = Repository(self.dir / "app.db")
        self.credentials = CredentialStore()
        self._last_event_ms = 0
        self.adapter = DemoAdapter() if demo else WxautoAdapter()
        self.wechat_status = self.adapter.connect()
        if not demo and self.wechat_status != AdapterStatus.CONNECTED:
            # 真实微信不可用时明确提示，并提供演示模式入口（不冒充已连接）
            log.warning("WeChat not connected: %s", getattr(self.adapter, "detail", ""))
        self.provider = self._make_provider()
        self.msg_coord = MessageCoordinator(self.repo)
        self.reply_coord = ReplyCoordinator(self.repo, self.provider)
        self.pool = QThreadPool.globalInstance()
        self.hotkey_note, self._hotkey_listener = self._setup_hotkeys()
        self.main = MainWindow(self.repo, self.credentials, str(self.dir), self.hotkey_note)
        self.reply = ReplyWindow()
        self._setup_tray()
        self._wire()
        self.main.refresh_sessions(self.adapter.list_sessions())
        self._refresh_overview()
        self.timer = QTimer(); self.timer.timeout.connect(self._tick); self.timer.start(800)

    def _make_provider(self):
        cfgd = self.repo.get_setting("model_config", {}) or {}
        cfg = ModelConfig(**{k: v for k, v in cfgd.items() if k in ModelConfig.__dataclass_fields__})
        key = self.credentials.get_api_key()
        if key:
            return OpenAICompatibleProvider(cfg, key)
        # 内置渠道链(UI 未配置时): Ark 主力 → 硅基接棒; 都没有才降级演示
        for name, base, model, k in embedded.available_providers():
            prov = OpenAICompatibleProvider(
                ModelConfig(base_url=base, model=model, timeout=45.0), k)
            prov.channel_label = name
            return prov
        return LocalDemoProvider()

    def model_status(self):
        if isinstance(self.provider, LocalDemoProvider):
            return "本地演示（无可用模型）"
        label = getattr(self.provider, "channel_label", "")
        model = self.provider.config.model
        return f"{label} {model}".strip() if label else f"已配置 {model}"

    def _refresh_overview(self):
        detail = getattr(self.adapter, "detail", "")
        st = self.msg_coord.stats
        self.main.refresh_overview(f"{self.wechat_status} {detail}".strip(),
                                   self.model_status(), self.msg_coord.paused,
                                   stats=st, last_event_ms=self._last_event_ms)

    def _setup_hotkeys(self):
        try:
            from pynput import keyboard as kb
            mapping = {"<ctrl>+<shift>+<space>": lambda: self._toggle_reply(),
                       "<ctrl>+<shift>+r": lambda: self._regen_all(""),
                       "<ctrl>+<shift>+p": lambda: self._set_paused(not self.msg_coord.paused),
                       "<ctrl>+<shift>+1": lambda: self.reply.copy_index(0),
                       "<ctrl>+<shift>+2": lambda: self.reply.copy_index(1),
                       "<ctrl>+<shift>+3": lambda: self.reply.copy_index(2)}
            listener = kb.GlobalHotKeys(mapping); listener.start()
            return "全局快捷键已注册（pynput）。注册冲突时系统可能不响应，请检查。", listener
        except Exception as e:
            return (f"全局快捷键不可用（{type(e).__name__}）：已降级为窗口内快捷键，"
                    "回复面板聚焦时 Ctrl+Shift+1/2/3 复制、Esc 隐藏。安装 pynput 后可启用全局快捷键。"), None

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(_tray_icon("#16A34A"))
        menu = QMenu()
        for text, fn in [("显示回复面板", self._toggle_reply), ("打开主控台", self.main.show),
                         ("暂停监听", lambda: self._set_paused(True)),
                         ("恢复监听", lambda: self._set_paused(False)),
                         ("设置", self.main.show), ("退出程序", self.quit)]:
            act = QAction(text, menu); act.triggered.connect(fn); menu.addAction(act)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip(f"微信 AI 助手：{self.wechat_status} / {self.model_status()}")
        self.tray.show()

    def _wire(self):
        self.main.model_saved.connect(self._model_saved)
        self.main.model_test.connect(self._model_test)
        self.main.model_deleted.connect(self._model_deleted)
        self.main.pause_toggled.connect(self._set_paused)
        self.main.clear_history.connect(lambda: (self.repo.clear_history(), self._refresh_overview()))
        self.main.demo_inject.connect(self._demo_inject)
        self.reply.regenerate_all.connect(self._regen_all)
        self.reply.regenerate_one.connect(self._regen_one)
        self.reply.edited_saved.connect(lambda s: self.repo.save_edited(s.id, s.edited_text))
        for i in range(3):
            QShortcut(QKeySequence(f"Ctrl+Shift+{i+1}"), self.reply,
                      activated=lambda i=i: self.reply.copy_index(i))
        QShortcut(QKeySequence("Esc"), self.reply, activated=self.reply.hide)

    # --- actions ---
    def _toggle_reply(self):
        self.reply.setVisible(not self.reply.isVisible())
        if self.reply.isVisible(): self.reply.raise_()
    def _set_paused(self, paused):
        self.msg_coord.paused = paused
        self.tray.setIcon(_tray_icon("#6B7280" if paused else "#16A34A"))
        self._refresh_overview()
    def _model_saved(self, cfg, api_key):
        if api_key:
            self.credentials.set_api_key(api_key)
        self.provider = self._make_provider()
        self.reply_coord.provider = self.provider
        self._refresh_overview()
    def _model_deleted(self):
        self.credentials.delete_api_key()
        self.provider = self._make_provider(); self.reply_coord.provider = self.provider
        self.main.m_result.setText("已删除 API Key，切换到本地演示模式。")
        self._refresh_overview()
    def _model_test(self):
        worker = _Worker(lambda: {"status": "ok", "text": self.provider.test_connection()})
        worker.signals.done.connect(
            lambda r: self.main.m_result.setText(r.get("text") or f"失败：{r.get('error')}"))
        self.pool.start(worker)
    def _demo_inject(self, session_id, content):
        if isinstance(self.adapter, DemoAdapter):
            s = self.repo.get_session(session_id)
            self.adapter.inject(session_id, s.name if s else "演示联系人", content)
            self._tick(force_flush=True)

    def _tick(self, force_flush=False):
        for msg in self.adapter.poll_new_messages():
            result = self.msg_coord.ingest(msg)
            if result == "buffered":
                rt = self.reply_coord.runtime(msg.session_id)
                rt.guard.note_new_message()
            if result in ("buffered", "duplicate", "filtered"):
                self._last_event_ms = int(time.time() * 1000)
        for sid, msgs in self.msg_coord.flush_due(force=force_flush):
            session = self.repo.get_session(sid)
            if session and session.auto_generate:
                self._generate(sid, msgs[-1])

    def _generate(self, session_id, trigger: Message, instruction=None, card=None):
        session = self.repo.get_session(session_id)
        context = self.repo.recent_messages(session_id, 20)
        self.reply.show_session(session.name if session else session_id, session_id,
            trigger.content,
            [f"{'我' if m.direction=='outgoing' else m.sender}: {m.content}" for m in context],
            "生成中…")
        self.reply.show()
        worker = _Worker(lambda: self.reply_coord.generate(session_id, trigger, instruction))
        worker.signals.done.connect(lambda r: self._on_generated(r, card))
        self.pool.start(worker)

    def _on_generated(self, result, card=None):
        status = result.get("status")
        if status == "failed":
            self.reply.status_label.setText(f"状态：生成失败 — {result.get('error')}（可重试）")
            self.tray.setIcon(_tray_icon("#D97706"))
            return
        if status == "stale":
            return  # 过期结果丢弃
        sugg = result.get("suggestions") or []
        if status == "queued":
            self.reply.note_queued(1)
            return
        if card is not None and sugg:
            match = next((s for s in sugg if s.style == card.suggestion.style), sugg[0])
            self.reply.replace_card_text(card, match.original_text)
        else:
            self.reply.set_suggestions(sugg)
        self.reply.status_label.setText("状态：已生成（复制后请自行回微信发送）")

    def _current_trigger(self):
        sid = self.reply.current_session_id
        if not sid: return None, None
        msgs = self.repo.recent_messages(sid, 1)
        return sid, (msgs[-1] if msgs else None)

    def _regen_all(self, instruction):
        sid, trigger = self._current_trigger()
        if trigger: self._generate(sid, trigger, instruction or None)
    def _regen_one(self, card):
        sid, trigger = self._current_trigger()
        if trigger:
            self._generate(sid, trigger, f"只重写{card.suggestion.style}风格这一条，换一种表达", card=card)

    def quit(self):
        self.timer.stop()
        if self._hotkey_listener:
            try: self._hotkey_listener.stop()
            except Exception: pass
        self.adapter.disconnect()
        self.repo.close()
        self.qt.quit()

    def run(self):
        self.main.show(); self.reply.show()
        return self.qt.exec()
