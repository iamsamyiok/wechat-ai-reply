from __future__ import annotations
import json
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QMainWindow, QWidget, QHBoxLayout, QVBoxLayout, QListWidget,
    QStackedWidget, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QLineEdit,
    QSpinBox, QDoubleSpinBox, QComboBox, QCheckBox, QMessageBox, QFileDialog, QFormLayout)
from ..domain.models import UserPreference
from ..infrastructure.llm import ModelConfig

PAGES = ["总览", "会话管理", "模型配置", "回复偏好", "隐私与数据", "快捷键", "关于"]
SHORTCUTS = [("Ctrl+Shift+Space", "显示/隐藏回复面板"), ("Ctrl+Shift+R", "重新生成当前建议"),
             ("Ctrl+Shift+C", "复制当前选中建议"), ("Ctrl+Shift+P", "暂停/恢复监听"),
             ("Ctrl+Shift+1/2/3", "复制第 1/2/3 条建议"), ("Esc", "隐藏面板")]

class MainWindow(QMainWindow):
    authorize_changed = Signal(str, bool, bool)   # session_id, authorized, auto_generate
    model_saved = Signal(object, str)             # ModelConfig, api_key(may be '')
    model_test = Signal()
    model_deleted = Signal()
    preferences_saved = Signal(object)
    pause_toggled = Signal(bool)
    clear_history = Signal()
    demo_inject = Signal(str, str)                # session_id, content
    def __init__(self, repo, credentials, data_dir: str, hotkey_note: str):
        super().__init__()
        self.repo, self.credentials, self.data_dir = repo, credentials, data_dir
        self.setWindowTitle("微信 AI 回复助手 — 主控台")
        self.resize(900, 620)
        central = QWidget(); self.setCentralWidget(central)
        root = QHBoxLayout(central)
        self.nav = QListWidget(); self.nav.addItems(PAGES); self.nav.setMaximumWidth(160)
        self.stack = QStackedWidget()
        root.addWidget(self.nav); root.addWidget(self.stack, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self._build_overview(); self._build_sessions(); self._build_model()
        self._build_preferences(); self._build_privacy(); self._build_shortcuts(hotkey_note)
        self._build_about()
        self.nav.setCurrentRow(0)

    def _page(self):
        w = QWidget(); lay = QVBoxLayout(w); self.stack.addWidget(w); return lay

    def _build_overview(self):
        lay = self._page()
        self.ov_wechat = QLabel("微信连接：未连接"); self.ov_model = QLabel("AI 模型：未配置")
        self.ov_listen = QLabel("监听状态：运行中"); self.ov_stats = QLabel("")
        self.ov_events = QLabel("最近事件：—"); self.ov_events.setWordWrap(True)
        for x in (self.ov_wechat, self.ov_model, self.ov_listen, self.ov_stats, self.ov_events):
            lay.addWidget(x)
        lay.addStretch()

    def refresh_overview(self, wechat_status, model_status, paused, stats=None, last_event_ms=0):
        sessions = self.repo.list_sessions()
        auth = sum(1 for s in sessions if s.authorized)
        self.ov_wechat.setText(f"微信连接：{wechat_status}")
        self.ov_model.setText(f"AI 模型：{model_status}")
        self.ov_listen.setText(f"监听状态：{'已暂停' if paused else '运行中'}")
        s = stats or {}
        self.ov_stats.setText(
            f"已授权会话：{auth}　今日消息：{self.repo.count_today('messages')}　"
            f"今日建议：{self.repo.count_today('reply_suggestions')}　"
            f"接收:{s.get('accepted', 0)} 去重:{s.get('duplicate', 0)} 过滤:{s.get('filtered', 0)}")
        import time as _t
        if last_event_ms:
            age = int(_t.time() * 1000) - last_event_ms
            self.ov_events.setText(f"最近事件：{max(age // 1000, 0)} 秒前")
        else:
            self.ov_events.setText("最近事件：—")

    def _build_sessions(self):
        lay = self._page()
        lay.addWidget(QLabel("默认不处理任何会话；勾选授权后才处理，取消授权立即停止。"))
        self.session_table = QTableWidget(0, 5)
        self.session_table.setHorizontalHeaderLabels(["会话名称", "类型", "授权", "自动生成", "状态"])
        lay.addWidget(self.session_table)
        row = QHBoxLayout()
        self.demo_input = QLineEdit(); self.demo_input.setPlaceholderText("演示模式：输入一条模拟对方消息")
        btn = QPushButton("注入模拟消息（演示）")
        btn.clicked.connect(self._inject_demo)
        row.addWidget(self.demo_input, 1); row.addWidget(btn); lay.addLayout(row)

    def refresh_sessions(self, adapter_sessions):
        for s in adapter_sessions:
            self.repo.upsert_session(s)
        sessions = self.repo.list_sessions()
        self.session_table.setRowCount(len(sessions))
        for i, s in enumerate(sessions):
            self.session_table.setItem(i, 0, QTableWidgetItem(s.name))
            self.session_table.setItem(i, 1, QTableWidgetItem("群聊" if s.session_type == "group" else "私聊"))
            for col, val in ((2, s.authorized), (3, s.auto_generate)):
                chk = QCheckBox(); chk.setChecked(val)
                chk.stateChanged.connect(lambda _st, sid=s.id: self._auth_row(sid))
                self.session_table.setCellWidget(i, col, chk)
            self.session_table.setItem(i, 4, QTableWidgetItem("正常" if s.authorized else "未授权"))
            self.session_table.item(i, 0).setData(Qt.UserRole, s.id)

    def _auth_row(self, sid):
        for i in range(self.session_table.rowCount()):
            if self.session_table.item(i, 0).data(Qt.UserRole) == sid:
                auth = self.session_table.cellWidget(i, 2).isChecked()
                auto = self.session_table.cellWidget(i, 3).isChecked()
                self.repo.set_authorized(sid, auth, auto)
                self.authorize_changed.emit(sid, auth, auto)

    def _inject_demo(self):
        text = self.demo_input.text().strip()
        if not text:
            return
        sessions = [s for s in self.repo.list_sessions() if s.authorized]
        if not sessions:
            QMessageBox.information(self, "演示", "请先在会话管理里授权一个演示会话。")
            return
        self.demo_inject.emit(sessions[0].id, text)
        self.demo_input.clear()

    def _build_model(self):
        lay = self._page(); form = QFormLayout()
        cfg = self.repo.get_setting("model_config", {}) or {}
        self.m_base = QLineEdit(cfg.get("base_url", "https://api.openai.com/v1"))
        self.m_key = QLineEdit(); self.m_key.setEchoMode(QLineEdit.Password)
        self.m_key.setPlaceholderText("留空则保留已保存的 Key")
        self.m_name = QLineEdit(cfg.get("model", "gpt-4o-mini"))
        self.m_timeout = QSpinBox(); self.m_timeout.setRange(5, 300); self.m_timeout.setValue(int(cfg.get("timeout", 60)))
        self.m_temp = QDoubleSpinBox(); self.m_temp.setRange(0, 2); self.m_temp.setSingleStep(0.1)
        self.m_temp.setValue(float(cfg.get("temperature", 0.7)))
        self.m_tokens = QSpinBox(); self.m_tokens.setRange(50, 8000); self.m_tokens.setValue(int(cfg.get("max_tokens", 800)))
        for label, w in [("API Base URL", self.m_base), ("API Key", self.m_key), ("Model Name", self.m_name),
                         ("超时(秒)", self.m_timeout), ("Temperature", self.m_temp), ("最大输出 Token", self.m_tokens)]:
            form.addRow(label, w)
        lay.addLayout(form)
        lay.addWidget(QLabel(f"API Key 存储：{self.credentials.backend_note}（不进 SQLite/日志）"))
        row = QHBoxLayout()
        for text, fn in [("保存配置", self._save_model), ("测试连接", lambda: self.model_test.emit()),
                         ("删除配置", lambda: self.model_deleted.emit())]:
            b = QPushButton(text); b.clicked.connect(fn); row.addWidget(b)
        lay.addLayout(row)
        self.m_result = QLabel(""); self.m_result.setWordWrap(True); lay.addWidget(self.m_result)
        lay.addStretch()

    def _save_model(self):
        cfg = ModelConfig(self.m_base.text().strip(), self.m_name.text().strip(),
                          float(self.m_timeout.value()), float(self.m_temp.value()), self.m_tokens.value())
        self.repo.set_setting("model_config", cfg.__dict__)
        self.model_saved.emit(cfg, self.m_key.text().strip())
        self.m_key.clear()
        self.m_result.setText("已保存。")

    def _build_preferences(self):
        lay = self._page(); form = QFormLayout()
        p = self.repo.load_preferences()
        self.p_lang = QLineEdit(p.language)
        self.p_length = QComboBox(); self.p_length.addItems(["short", "medium", "long"])
        self.p_length.setCurrentText(p.length)
        self.p_humor = QSpinBox(); self.p_humor.setRange(0, 3); self.p_humor.setValue(p.humor)
        self.p_emoji = QSpinBox(); self.p_emoji.setRange(0, 3); self.p_emoji.setValue(p.emoji)
        self.p_ask = QCheckBox("是否主动提问"); self.p_ask.setChecked(p.ask_questions)
        self.p_time = QCheckBox("避免承诺具体时间"); self.p_time.setChecked(p.avoid_time_commitments)
        self.p_enth = QCheckBox("避免过度热情"); self.p_enth.setChecked(p.avoid_overenthusiasm)
        self.p_formal = QCheckBox("避免过于正式"); self.p_formal.setChecked(p.avoid_formality)
        form.addRow("默认语言", self.p_lang); form.addRow("回复长度", self.p_length)
        form.addRow("幽默程度 0-3", self.p_humor); form.addRow("表情程度 0-3", self.p_emoji)
        lay.addLayout(form)
        for c in (self.p_ask, self.p_time, self.p_enth, self.p_formal): lay.addWidget(c)
        b = QPushButton("保存偏好"); b.clicked.connect(self._save_prefs); lay.addWidget(b)
        lay.addStretch()

    def _save_prefs(self):
        p = UserPreference(language=self.p_lang.text(), length=self.p_length.currentText(),
            humor=self.p_humor.value(), emoji=self.p_emoji.value(), ask_questions=self.p_ask.isChecked(),
            avoid_time_commitments=self.p_time.isChecked(), avoid_overenthusiasm=self.p_enth.isChecked(),
            avoid_formality=self.p_formal.isChecked())
        self.repo.save_preferences(p); self.preferences_saved.emit(p)

    def _build_privacy(self):
        lay = self._page()
        lay.addWidget(QLabel(f"本地数据目录：{self.data_dir}\n聊天记录只存本地；仅把授权会话的必要上下文发给用户配置的模型 API。"))
        self.btn_pause = QPushButton("暂停监听")
        self.btn_pause.clicked.connect(lambda: self.pause_toggled.emit(True))
        btn_resume = QPushButton("恢复监听")
        btn_resume.clicked.connect(lambda: self.pause_toggled.emit(False))
        btn_clear = QPushButton("清理历史记录")
        btn_clear.clicked.connect(self._clear)
        btn_export = QPushButton("导出数据 (JSON)")
        btn_export.clicked.connect(self._export)
        for b in (self.btn_pause, btn_resume, btn_clear, btn_export): lay.addWidget(b)
        lay.addStretch()

    def _clear(self):
        if QMessageBox.question(self, "确认", "删除全部消息与建议历史？") == QMessageBox.Yes:
            self.clear_history.emit()

    def _export(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出", "export.json", "JSON (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.repo.export_json(), f, ensure_ascii=False, indent=1)

    def _build_shortcuts(self, note):
        lay = self._page()
        lay.addWidget(QLabel(note))
        t = QTableWidget(len(SHORTCUTS), 2)
        t.setHorizontalHeaderLabels(["快捷键", "功能"])
        for i, (k, v) in enumerate(SHORTCUTS):
            t.setItem(i, 0, QTableWidgetItem(k)); t.setItem(i, 1, QTableWidgetItem(v))
        lay.addWidget(t)

    def _build_about(self):
        lay = self._page()
        lay.addWidget(QLabel("微信 AI 回复建议助手 V0.1\n微信负责聊天，AI 负责建议，用户负责表达。\n"
                             "不自动发送；未授权会话不处理；无 Hook/注入/解密。"))
        lay.addStretch()

    def closeEvent(self, e):
        e.ignore(); self.hide()  # 隐藏到托盘，后台继续
