import json, threading, time
import pytest
from wechat_ai_reply.domain.models import Session, Message, UserPreference
from wechat_ai_reply.domain.states import EditGuard
from wechat_ai_reply.infrastructure.database import Repository
from wechat_ai_reply.infrastructure.llm import (parse_replies, LLMError,
    OpenAICompatibleProvider, ModelConfig, LocalDemoProvider)
from wechat_ai_reply.infrastructure.credentials import CredentialStore
from wechat_ai_reply.infrastructure.wechat import DemoAdapter, WxautoAdapter, AdapterStatus
from wechat_ai_reply.application.coordinator import MessageCoordinator, ReplyCoordinator

@pytest.fixture
def repo(tmp_path):
    r = Repository(tmp_path / "t.db")
    yield r; r.close()

def auth_session(repo, sid="s1", auto=True):
    repo.upsert_session(Session(id=sid, name=sid))
    repo.set_authorized(sid, True, auto)
    return repo.get_session(sid)

# --- database ---
def test_db_session_roundtrip(repo):
    auth_session(repo)
    s = repo.get_session("s1")
    assert s.authorized and s.auto_generate

def test_db_message_dedup_fingerprint(repo):
    auth_session(repo)
    m = Message(session_id="s1", sender="A", content="hi", timestamp="2026-01-01T10:00:00+00:00")
    assert repo.add_message(m)
    m2 = Message(session_id="s1", sender="A", content="hi", timestamp="2026-01-01T10:00:00+00:00")
    assert not repo.add_message(m2)

def test_db_preferences_and_settings(repo):
    repo.save_preferences(UserPreference(humor=3))
    assert repo.load_preferences().humor == 3
    repo.set_setting("model_config", {"model": "x"})
    assert repo.get_setting("model_config")["model"] == "x"
    with pytest.raises(ValueError):
        repo.set_setting("api_key", "secret")

def test_db_foreign_key(repo):
    # 外键约束：不存在的会话不能插入消息（add_message 返回 False 且无记录）
    assert repo.add_message(Message(session_id="nope", sender="A", content="x")) is False
    assert repo.recent_messages("nope") == []

def test_db_clear_and_export(repo):
    auth_session(repo)
    repo.add_message(Message(session_id="s1", sender="A", content="hi"))
    assert repo.export_json()["messages"]
    repo.clear_history()
    assert repo.export_json()["messages"] == []

# --- coordinator: auth / dedup / filter / merge ---
def test_unauthorized_not_processed(repo):
    repo.upsert_session(Session(id="s1", name="s1"))  # not authorized
    c = MessageCoordinator(repo)
    assert c.ingest(Message(session_id="s1", sender="A", content="hi")) == "unauthorized"
    assert repo.recent_messages("s1") == []

def test_filter_non_text_and_outgoing(repo):
    auth_session(repo); c = MessageCoordinator(repo)
    assert c.ingest(Message(session_id="s1", sender="A", content="[图片]", message_type="image")) == "filtered"
    assert c.ingest(Message(session_id="s1", sender="我", content="hi", direction="outgoing")) == "filtered"

def test_merge_continuous_messages(repo):
    auth_session(repo); c = MessageCoordinator(repo, merge_wait=1.2, max_merge_wait=4.0)
    c.ingest(Message(session_id="s1", sender="A", content="在吗"), now=0.0)
    c.ingest(Message(session_id="s1", sender="A", content="周末吃饭吗"), now=0.5)
    assert c.flush_due(now=1.0) == []          # 还在合并等待
    out = c.flush_due(now=1.8)
    assert len(out) == 1 and len(out[0][1]) == 2

def test_merge_max_wait(repo):
    auth_session(repo); c = MessageCoordinator(repo, merge_wait=10, max_merge_wait=4.0)
    c.ingest(Message(session_id="s1", sender="A", content="a"), now=0.0)
    assert len(c.flush_due(now=4.1)) == 1

def test_paused(repo):
    auth_session(repo); c = MessageCoordinator(repo); c.paused = True
    assert c.ingest(Message(session_id="s1", sender="A", content="hi")) == "paused"

# --- generation: isolation / stale / edit guard ---
def test_generate_three_suggestions(repo):
    auth_session(repo)
    m = Message(session_id="s1", sender="A", content="周末吃饭吗")
    repo.add_message(m)
    rc = ReplyCoordinator(repo, LocalDemoProvider())
    r = rc.generate("s1", m)
    assert r["status"] == "completed" and len(r["suggestions"]) == 3
    assert [s.style for s in r["suggestions"]] == ["natural", "polite", "concise"]
    assert len(repo.latest_suggestions("s1")) == 3

def test_session_isolation(repo):
    auth_session(repo, "s1"); auth_session(repo, "s2")
    rc = ReplyCoordinator(repo, LocalDemoProvider())
    m1 = Message(session_id="s1", sender="A", content="问题一"); repo.add_message(m1)
    m2 = Message(session_id="s2", sender="B", content="问题二"); repo.add_message(m2)
    rc.generate("s1", m1); rc.generate("s2", m2)
    assert all("问题一" in s.original_text or s.style != "natural" for s in repo.latest_suggestions("s1"))
    assert "问题二" in repo.latest_suggestions("s2")[0].original_text
    assert "问题二" not in repo.latest_suggestions("s1")[0].original_text

def test_stale_generation_discarded(repo):
    auth_session(repo)
    m = Message(session_id="s1", sender="A", content="hi"); repo.add_message(m)
    class SlowProvider:
        def __init__(self): self.rc = None
        def generate_replies(self, req):
            # 模拟生成期间来了新一轮：推进 current_generation_id
            self.rc.runtime("s1").current_generation_id = "newer"
            return LocalDemoProvider().generate_replies(req)
    p = SlowProvider(); rc = ReplyCoordinator(repo, p); p.rc = rc
    r = rc.generate("s1", m)
    assert r["status"] == "stale"
    assert repo.latest_suggestions("s1") == []

def test_edit_guard_queues_result(repo):
    auth_session(repo)
    m = Message(session_id="s1", sender="A", content="hi"); repo.add_message(m)
    rc = ReplyCoordinator(repo, LocalDemoProvider())
    rt = rc.runtime("s1"); rt.guard.begin_edit("我正在编辑")
    r = rc.generate("s1", m)
    assert r["status"] == "queued"
    assert rt.suggestions == []                      # 未覆盖
    queued = rt.guard.end_edit()
    assert queued and len(queued) == 3

def test_edit_guard_unit():
    g = EditGuard(); g.begin_edit("x")
    assert g.apply_result([1]) == "queued"
    g.note_new_message(); assert g.pending_new_messages == 1
    assert g.end_edit() == [1]

def test_provider_failure_isolated(repo):
    auth_session(repo)
    m = Message(session_id="s1", sender="A", content="hi"); repo.add_message(m)
    class Bad:
        def generate_replies(self, req): raise LLMError("timeout")
    rc = ReplyCoordinator(repo, Bad())
    r = rc.generate("s1", m)
    assert r["status"] == "failed" and "timeout" in r["error"]

# --- AI output validation ---
GOOD = json.dumps({"replies": [{"style": "natural", "text": "好呀"},
    {"style": "polite", "text": "好的，谢谢"}, {"style": "concise", "text": "好"}]}, ensure_ascii=False)

def test_parse_good():
    assert [s for s, _ in parse_replies(GOOD)] == ["natural", "polite", "concise"]

@pytest.mark.parametrize("bad", ["", "不是json", '{"replies":[]}',
    '{"replies":[{"style":"natural","text":"x"}]}',
    '{"replies":[{"style":"natural","text":""},{"style":"polite","text":"y"},{"style":"concise","text":"z"}]}',
    '{"replies":[{"style":"x","text":"a"},{"style":"polite","text":"y"},{"style":"concise","text":"z"}]}'])
def test_parse_bad(bad):
    with pytest.raises(LLMError):
        parse_replies(bad)

def test_provider_repair_retry():
    import httpx
    calls = []
    def handler(request):
        calls.append(1)
        content = "垃圾输出" if len(calls) == 1 else GOOD
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    p = OpenAICompatibleProvider(ModelConfig(), "sk-test",
                                 transport=httpx.MockTransport(handler))
    from wechat_ai_reply.domain.models import ReplyRequest
    req = ReplyRequest("s1", "m1", "g1", "private",
                       [Message(session_id="s1", sender="A", content="hi")], {})
    assert len(p.generate_replies(req)) == 3
    assert len(calls) == 2

def test_provider_no_key():
    p = OpenAICompatibleProvider(ModelConfig(), None)
    from wechat_ai_reply.domain.models import ReplyRequest
    with pytest.raises(LLMError):
        p.generate_replies(ReplyRequest("s1", "m", "g", "private", [], {}))

# --- credentials / adapters ---
def test_credential_store_roundtrip():
    cs = CredentialStore()
    cs.set_api_key("sk-secret-123")
    assert cs.get_api_key() == "sk-secret-123"
    cs.delete_api_key()
    assert cs.get_api_key() is None

def test_demo_adapter_is_labeled_demo():
    a = DemoAdapter()
    assert a.connect() == AdapterStatus.DEMO
    a.inject("demo-alice", "A", "你好")
    msgs = a.poll_new_messages()
    assert len(msgs) == 1 and a.poll_new_messages() == []

def test_wxauto_adapter_unavailable_off_windows():
    import platform
    if platform.system() == "Windows":
        pytest.skip("Windows 环境另行验证")
    a = WxautoAdapter()
    assert a.connect() == AdapterStatus.DISCONNECTED
    assert a.list_sessions() == [] and a.poll_new_messages() == []

def test_no_send_code_in_wechat_adapter():
    import pathlib
    src = pathlib.Path(__file__).parent.parent / "src/wechat_ai_reply/infrastructure/wechat.py"
    text = src.read_text(encoding="utf-8")
    for forbidden in ("SendMsg", "SendFiles", "quick_send", "SendText"):
        assert forbidden not in text
