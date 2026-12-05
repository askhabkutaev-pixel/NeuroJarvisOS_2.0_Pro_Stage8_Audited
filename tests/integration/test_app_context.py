from __future__ import annotations

from neurojarvis.ai.core import AISettings
from neurojarvis.app.context import build_app_context
from neurojarvis.application.mode_router import ModeRequest
from neurojarvis.config import AppConfig
from neurojarvis.domain.models import AppMode


class FakeProvider:
    def __init__(self):
        self.last_messages = None

    def stream_chat(self, model, messages, **kwargs):
        self.last_messages = messages
        yield f"reply-from-{model}"

    def cancel_active(self):
        return None


def test_shared_context_wires_all_three_modes_and_one_store(tmp_path):
    context = build_app_context(AppConfig(model="stub-model"), tmp_path / "app.sqlite3", provider=FakeProvider())
    try:
        assert context.programming.repository.store is context.chat_store
        assert context.english.repository.store is context.chat_store
        assert context.assistant.ai_core is context.ai_core
        assert context.programming.ai_core is context.ai_core
        assert context.english.ai_core is context.ai_core
        assert context.assistant.tool_registry is context.tool_registry

        result = context.mode_router.handle(
            ModeRequest(AppMode.ENGLISH, [{"role": "user", "content": "Let's practise."}])
        )
        assert result == "reply-from-stub-model"
        assert context.state.snapshot().mode == AppMode.ENGLISH
        assert context.state.snapshot().busy is False
        chat_id = context.mode_router.last_chat_id(AppMode.ENGLISH)
        assert chat_id
        history = context.chat_store.get_messages(chat_id)
        assert [item.role for item in history] == ["user", "assistant"]
        assert context.chat_store.get_chat(chat_id).mode == "english"
        events = context.chat_store.transaction()
        with events as conn:
            count = conn.execute("SELECT COUNT(*) FROM interaction_events WHERE mode='english'").fetchone()[0]
        assert count >= 2

        context.notifications.notify("Saved", "A local notification", "success")
        assert context.learning.list_notifications()[0]["title"] == "Saved"
    finally:
        context.close()


def test_mode_switching_reuses_one_context_and_keeps_separate_chat_histories(tmp_path):
    context = build_app_context(AppConfig(model="stub-model"), tmp_path / "app.sqlite3", provider=FakeProvider())
    try:
        created = {}
        for mode in (AppMode.ASSISTANT, AppMode.PROGRAMMING, AppMode.ENGLISH):
            reply = context.mode_router.handle(
                ModeRequest(mode, [{"role": "user", "content": f"hello {mode.value}"}])
            )
            assert reply == "reply-from-stub-model"
            chat_id = context.mode_router.last_chat_id(mode)
            assert chat_id
            created[mode] = chat_id
            assert context.chat_store.get_chat(chat_id).mode == mode.value
            assert context.chat_store.get_messages(chat_id)[0].content == f"hello {mode.value}"
            assert context.state.snapshot().mode == mode
            assert context.state.snapshot().busy is False
        assert len(set(created.values())) == 3
        assert len(context.chat_store.list_chats()) == 3
        assert context.programming.ai_core is context.ai_core
        assert context.english.ai_core is context.ai_core
        assert context.assistant.ai_core is context.ai_core
    finally:
        context.close()


def test_mode_router_restores_saved_history_for_short_follow_up_requests(tmp_path):
    provider = FakeProvider()
    context = build_app_context(AppConfig(model="history-model"), tmp_path / "history.sqlite3", provider=provider)
    try:
        first = context.mode_router.handle(
            ModeRequest(AppMode.PROGRAMMING, [{"role": "user", "content": "Explain variables"}])
        )
        chat_id = context.mode_router.last_chat_id(AppMode.PROGRAMMING)
        assert first == "reply-from-history-model"
        provider.last_messages = None
        context.mode_router.handle(
            ModeRequest(AppMode.PROGRAMMING, [{"role": "user", "content": "Give me an example"}], chat_id=chat_id)
        )
        conversational = [item for item in provider.last_messages if item["role"] in {"user", "assistant"}]
        assert conversational == [
            {"role": "user", "content": "Explain variables"},
            {"role": "assistant", "content": "reply-from-history-model"},
            {"role": "user", "content": "Give me an example"},
        ]
        stored = context.chat_store.get_messages(chat_id)
        assert [item.role for item in stored] == ["user", "assistant", "user", "assistant"]
    finally:
        context.close()


def test_app_context_closes_sqlite_when_provider_construction_fails(monkeypatch, tmp_path):
    import pytest
    import neurojarvis.app.context as app_context_module

    closed = []
    original_close = app_context_module.ChatStore.close

    def tracked_close(store):
        closed.append(True)
        original_close(store)

    monkeypatch.setattr(app_context_module.ChatStore, "close", tracked_close)
    with pytest.raises(ValueError):
        build_app_context(AppConfig(ollama_url="not-an-absolute-url"), tmp_path / "broken.sqlite3")
    assert closed == [True]
