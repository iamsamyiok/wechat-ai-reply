import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import pytest
from wechat_ai_reply.domain.models import Session, Message, ReplySuggestion
from wechat_ai_reply.infrastructure.database import Repository
from wechat_ai_reply.infrastructure.credentials import CredentialStore
from wechat_ai_reply.presentation.reply_window import ReplyWindow
from wechat_ai_reply.presentation.main_window import MainWindow

def sugg(style, text):
    return ReplySuggestion(session_id="s1", trigger_message_id="m1",
                           generation_id="g1", style=style, original_text=text)

def test_reply_window_cards_and_copy(qtbot):
    w = ReplyWindow(); qtbot.addWidget(w)
    w.show_session("联系人A", "s1", "周末吃饭吗", ["A: 周末吃饭吗"], "已生成")
    w.set_suggestions([sugg("natural", "好呀"), sugg("polite", "好的谢谢"), sugg("concise", "好")])
    assert len(w.cards) == 3
    w.copy_index(0)
    from PySide6.QtWidgets import QApplication
    assert QApplication.clipboard().text() == "好呀"

def test_reply_window_edit_protection_visual(qtbot):
    w = ReplyWindow(); qtbot.addWidget(w)
    w.set_suggestions([sugg("natural", "好呀"), sugg("polite", "好的"), sugg("concise", "好")])
    card = w.cards[0]
    card.btn_edit.click()
    assert w.is_editing
    card.editor.setPlainText("改好的回复")
    card.btn_save.click()
    assert not w.is_editing
    assert card.suggestion.edited_text == "改好的回复"
    assert card.suggestion.original_text == "好呀"  # 原始建议保留

def test_main_window_pages_and_sessions(qtbot, tmp_path):
    repo = Repository(tmp_path / "t.db")
    w = MainWindow(repo, CredentialStore(), str(tmp_path), "快捷键说明")
    qtbot.addWidget(w)
    assert w.stack.count() == 7
    w.refresh_sessions([Session(id="demo-alice", name="演示联系人 A（模拟）")])
    assert w.session_table.rowCount() == 1
    repo.close()
