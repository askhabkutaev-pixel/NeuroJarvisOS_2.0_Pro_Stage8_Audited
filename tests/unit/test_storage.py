from __future__ import annotations

from pathlib import Path
import sqlite3

from neurojarvis.storage.database import ChatStore
from neurojarvis.storage.learning_repository import LearningRepository


def test_legacy_chat_store_remains_compatible(tmp_path: Path):
    store = ChatStore(tmp_path / "history.sqlite3")
    chat = store.create_chat("qwen", "Test")
    store.add_message(chat.id, "user", "hello")
    messages = store.get_messages(chat.id)
    assert len(messages) == 1
    assert messages[0].content == "hello"
    store.close()


def test_learning_migrations_and_profile_settings(tmp_path: Path):
    store = ChatStore(tmp_path / "history.sqlite3")
    repo = LearningRepository(store)
    assert repo.get_profile()["id"] == "local"
    repo.update_profile(display_name="Learner", preferred_language="en")
    repo.set_setting("theme", {"mode": "dark"})
    assert repo.get_profile()["display_name"] == "Learner"
    assert repo.get_setting("theme") == {"mode": "dark"}
    with store.transaction() as conn:
        version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    assert version == 3
    store.close()


def test_programming_submissions_and_progress_persist(repository):
    submission_id = repository.save_submission("task-1", "print(2)", {"status": "passed", "passed": 1, "total": 1})
    assert submission_id
    history = repository.list_submissions("task-1")
    assert history[0]["code"] == "print(2)"
    progress = repository.update_programming_progress("basics", completed=True, mistake=False, task_id="task-1")
    assert progress["attempts"] == 1
    assert progress["completed"] == 1


def test_mistakes_are_aggregated(repository):
    repository.record_mistake("programming", "conditions", "NameError", "Undefined variable")
    repository.record_mistake("programming", "conditions", "NameError", "Undefined variable")
    mistakes = repository.list_mistakes("programming")
    assert mistakes[0]["occurrences"] == 2


def test_english_vocabulary_review_updates_schedule(repository):
    word_id = repository.add_vocabulary("  travel  ", "путешествовать", "I love to travel", "A2")
    word = repository.list_vocabulary()[0]
    assert word["word"] == "travel"
    reviewed = repository.review_vocabulary(word_id, 5)
    assert reviewed["repetitions"] == 1
    assert reviewed["interval_days"] == 1
    assert repository.get_english_progress()["vocabulary_size"] == 1


def test_backup_creates_readable_sqlite_copy(repository, tmp_path):
    destination = tmp_path / "backups" / "snapshot.sqlite3"
    repository.backup(destination)
    conn = sqlite3.connect(destination)
    try:
        row = conn.execute("SELECT id FROM user_profiles WHERE id='local'").fetchone()
        assert row == ("local",)
    finally:
        conn.close()


def test_notifications_can_be_persisted_and_marked_read(repository):
    repository.add_notification("Title", "Message", "info")
    items = repository.list_notifications(unread_only=True)
    assert len(items) == 1
    repository.mark_notification_read(items[0]["id"])
    assert repository.list_notifications(unread_only=True) == []


def test_mode_column_migration_preserves_legacy_chats(tmp_path):
    database = tmp_path / "legacy.sqlite3"
    conn = sqlite3.connect(database)
    conn.executescript(
        "CREATE TABLE chats (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, model TEXT NOT NULL);"
        "INSERT INTO chats VALUES ('old-chat','Old title','2025-01-01','2025-01-01','old-model');"
        "CREATE TABLE messages (id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE, "
        "role TEXT NOT NULL CHECK(role IN ('system','user','assistant')), content TEXT NOT NULL, created_at TEXT NOT NULL, image_path TEXT);"
        "INSERT INTO messages(chat_id,role,content,created_at) VALUES ('old-chat','user','keep this history','2025-01-01');"
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL);"
        "INSERT INTO schema_migrations VALUES (1,'2025-01-01');"
    )
    conn.commit()
    conn.close()

    store = ChatStore(database)
    try:
        old_chat = store.get_chat("old-chat")
        assert old_chat is not None
        assert old_chat.mode == "assistant"
        assert old_chat.title == "Old title"
        assert store.list_chats(mode="assistant")[0].id == "old-chat"
        old_messages = store.get_messages("old-chat")
        assert len(old_messages) == 1
        assert old_messages[0].content == "keep this history"
        with store.transaction() as connection:
            assert connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == 3
    finally:
        store.close()


def test_chat_modes_share_existing_history_schema(repository):
    chat = repository.store.create_chat("qwen", "Python loops", mode="programming")
    repository.store.add_message(chat.id, "user", "Explain range()")
    repository.store.add_message(chat.id, "assistant", "It creates a sequence.")
    saved = repository.store.get_chat(chat.id)
    assert saved is not None and saved.mode == "programming"
    messages = repository.store.get_messages(chat.id)
    assert [item.role for item in messages] == ["user", "assistant"]


def test_hint_history_is_scoped_to_profile(repository):
    repository.save_hint("task-1", 1, "Start by reading the input")
    hints = repository.list_hints("task-1")
    assert len(hints) == 1
    assert hints[0]["hint_text"] == "Start by reading the input"
