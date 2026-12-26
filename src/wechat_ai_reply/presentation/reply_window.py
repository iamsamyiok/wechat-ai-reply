from __future__ import annotations
from PySide6.QtCore import Qt, Signal, QSettings
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                               QTextEdit, QLineEdit, QScrollArea, QFrame, QApplication)
from ..domain.models import STYLES

STYLE_NAMES = dict(STYLES)

class SuggestionCard(QFrame):
    copy_requested = Signal(object)
    regen_requested = Signal(object)
    edit_state_changed = Signal(bool, object)
    def __init__(self, suggestion):
        super().__init__()
        self.suggestion = suggestion
        self.setFrameShape(QFrame.StyledPanel)
        lay = QVBoxLayout(self)
        self.title = QLabel(f"{STYLE_NAMES.get(suggestion.style, suggestion.style)}")
        self.title.setStyleSheet("font-weight:bold")
        self.editor = QTextEdit(suggestion.display_text)
        self.editor.setReadOnly(True)
        self.editor.setMaximumHeight(90)
        lay.addWidget(self.title); lay.addWidget(self.editor)
        row = QHBoxLayout()
        self.btn_edit = QPushButton("编辑"); self.btn_copy = QPushButton("复制")
        self.btn_regen = QPushButton("重新生成")
        self.btn_save = QPushButton("保存修改"); self.btn_save.hide()
        self.btn_cancel = QPushButton("取消编辑"); self.btn_cancel.hide()
        for b in (self.btn_edit, self.btn_copy, self.btn_regen, self.btn_save, self.btn_cancel):
            row.addWidget(b)
        lay.addLayout(row)
        self._before_edit = ""
        self.btn_edit.clicked.connect(self._begin)
        self.btn_copy.clicked.connect(lambda: self.copy_requested.emit(self))
        self.btn_regen.clicked.connect(lambda: self.regen_requested.emit(self))
        self.btn_save.clicked.connect(self._save)
        self.btn_cancel.clicked.connect(self._cancel)
    def _begin(self):
        self._before_edit = self.editor.toPlainText()
        self.editor.setReadOnly(False)
        self.setStyleSheet("QFrame{border:2px solid #2563EB}")
        self.btn_edit.hide(); self.btn_save.show(); self.btn_cancel.show()
        self.edit_state_changed.emit(True, self)
    def _save(self):
        self.suggestion.edited_text = self.editor.toPlainText()
        self._end(); self.edit_state_changed.emit(False, self)
    def _cancel(self):
        self.editor.setPlainText(self._before_edit)
        self._end(); self.edit_state_changed.emit(False, self)
    def _end(self):
        self.editor.setReadOnly(True); self.setStyleSheet("")
        self.btn_edit.show(); self.btn_save.hide(); self.btn_cancel.hide()
    @property
    def text(self): return self.editor.toPlainText()

class ReplyWindow(QWidget):
    """独立置顶浮动回复窗口。只展示/编辑，不访问微信底层。"""
    regenerate_all = Signal(str)          # custom instruction
    regenerate_one = Signal(object)       # card
    edited_saved = Signal(object)         # suggestion
    def __init__(self):
        super().__init__()
        self.setWindowTitle("微信 AI 回复助手")
        self.setWindowFlags(Qt.Window | Qt.WindowStaysOnTopHint)
        self.resize(420, 650); self.setMinimumSize(360, 420); self.setMaximumWidth(560)
        self.cards: list[SuggestionCard] = []
        self.current_session_id = None
        lay = QVBoxLayout(self)
        self.session_label = QLabel("会话：—")
        self.status_label = QLabel("状态：等待新消息")
        self.queue_label = QLabel(""); self.queue_label.setStyleSheet("color:#D97706")
        self.latest_label = QLabel("最新消息：—"); self.latest_label.setWordWrap(True)
        self.btn_context = QPushButton("查看上下文 ▼")
        self.context_view = QTextEdit(); self.context_view.setReadOnly(True); self.context_view.hide()
        self.context_view.setMaximumHeight(160)
        lay.addWidget(self.session_label); lay.addWidget(self.status_label)
        lay.addWidget(self.queue_label); lay.addWidget(self.latest_label)
        lay.addWidget(self.btn_context); lay.addWidget(self.context_view)
        self.btn_context.clicked.connect(self._toggle_context)
        self.scroll = QScrollArea(); self.scroll.setWidgetResizable(True)
        self.cards_host = QWidget(); self.cards_layout = QVBoxLayout(self.cards_host)
        self.cards_layout.addStretch()
        self.scroll.setWidget(self.cards_host)
        lay.addWidget(self.scroll, 1)
        self.instruction = QLineEdit()
        self.instruction.setPlaceholderText("自定义调整，如：委婉一点，短一些……")
        self.btn_generate = QPushButton("生成建议")
        row = QHBoxLayout(); row.addWidget(self.instruction, 1); row.addWidget(self.btn_generate)
        lay.addLayout(row)
        self.toast = QLabel(""); lay.addWidget(self.toast)
        self.btn_generate.clicked.connect(
            lambda: self.regenerate_all.emit(self.instruction.text().strip()))
        self._restore_geometry()

    def _toggle_context(self):
        vis = not self.context_view.isVisible()
        self.context_view.setVisible(vis)
        self.btn_context.setText("收起上下文 ▲" if vis else "查看上下文 ▼")

    def show_session(self, session_name, session_id, latest_text, context_lines, status):
        self.current_session_id = session_id
        self.session_label.setText(f"会话：{session_name}")
        self.latest_label.setText(f"最新消息：{latest_text}")
        self.context_view.setPlainText("\n".join(context_lines))
        self.status_label.setText(f"状态：{status}")

    def set_suggestions(self, suggestions):
        for c in self.cards:
            self.cards_layout.removeWidget(c); c.deleteLater()
        self.cards = []
        for s in suggestions:
            card = SuggestionCard(s)
            card.copy_requested.connect(self._copy)
            card.regen_requested.connect(lambda c: self.regenerate_one.emit(c))
            card.edit_state_changed.connect(self._edit_state)
            self.cards_layout.insertWidget(self.cards_layout.count() - 1, card)
            self.cards.append(card)
        self.queue_label.setText("")

    def replace_card_text(self, card, new_text):
        card.suggestion.original_text = new_text
        card.suggestion.edited_text = None
        card.editor.setPlainText(new_text)

    def _copy(self, card):
        QApplication.clipboard().setText(card.text)
        self.toast.setText("已复制，可以回到微信发送。")

    def copy_index(self, i: int):
        if 0 <= i < len(self.cards):
            self._copy(self.cards[i])

    def _edit_state(self, editing, card):
        if not editing and card.suggestion.edited_text is not None:
            self.edited_saved.emit(card.suggestion)

    @property
    def is_editing(self):
        return any(not c.editor.isReadOnly() for c in self.cards)

    def note_queued(self, n: int):
        self.queue_label.setText(f"有 {n} 轮新建议已排队，编辑结束后显示（不会覆盖你的编辑）")

    def _restore_geometry(self):
        s = QSettings("WeChatAIReply", "ReplyWindow")
        geo = s.value("geometry")
        if geo: self.restoreGeometry(geo)
    def closeEvent(self, e):
        QSettings("WeChatAIReply", "ReplyWindow").setValue("geometry", self.saveGeometry())
        e.ignore(); self.hide()  # 关闭只隐藏，后台继续
