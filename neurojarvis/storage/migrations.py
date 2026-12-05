from __future__ import annotations

from datetime import datetime, timezone
import sqlite3

SCHEMA_VERSION = 3


def apply_migrations(connection: sqlite3.Connection) -> None:
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    row = connection.execute("SELECT MAX(version) AS version FROM schema_migrations").fetchone()
    current = int(row["version"] or 0) if row else 0
    if current < 1:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS user_profiles (
                id TEXT PRIMARY KEY,
                display_name TEXT NOT NULL,
                preferred_language TEXT NOT NULL DEFAULT 'ru',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS user_settings (
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                setting_key TEXT NOT NULL,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(profile_id, setting_key)
            );
            CREATE TABLE IF NOT EXISTS learning_lessons (
                id TEXT PRIMARY KEY,
                mode TEXT NOT NULL CHECK(mode IN ('programming','english')),
                title TEXT NOT NULL,
                topic TEXT NOT NULL,
                level TEXT NOT NULL,
                content_json TEXT NOT NULL,
                order_index INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_lessons_mode_order ON learning_lessons(mode, order_index);
            CREATE TABLE IF NOT EXISTS learning_tasks (
                id TEXT PRIMARY KEY,
                lesson_id TEXT NOT NULL REFERENCES learning_lessons(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                task_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS code_submissions (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                task_id TEXT NOT NULL,
                code TEXT NOT NULL,
                status TEXT NOT NULL,
                passed INTEGER NOT NULL,
                total INTEGER NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_code_submissions_profile_task
                ON code_submissions(profile_id, task_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS programming_progress (
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                topic TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                mistake_count INTEGER NOT NULL DEFAULT 0,
                last_task_id TEXT,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(profile_id, topic)
            );
            CREATE TABLE IF NOT EXISTS learner_mistakes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                mode TEXT NOT NULL,
                topic TEXT NOT NULL,
                signature TEXT NOT NULL,
                explanation TEXT NOT NULL,
                occurrences INTEGER NOT NULL DEFAULT 1,
                last_seen_at TEXT NOT NULL,
                UNIQUE(profile_id, mode, topic, signature)
            );
            CREATE TABLE IF NOT EXISTS learning_hints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                task_id TEXT NOT NULL,
                level INTEGER NOT NULL,
                hint_text TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS english_scenarios (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                level TEXT NOT NULL,
                system_prompt TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS english_sessions (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                scenario_id TEXT NOT NULL,
                level TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_english_sessions_profile ON english_sessions(profile_id, started_at DESC);
            CREATE TABLE IF NOT EXISTS english_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL REFERENCES english_sessions(id) ON DELETE CASCADE,
                user_text TEXT NOT NULL,
                tutor_text TEXT NOT NULL,
                corrections_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vocabulary_items (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                word TEXT NOT NULL,
                translation TEXT NOT NULL,
                example TEXT NOT NULL DEFAULT '',
                level TEXT NOT NULL DEFAULT 'A1',
                interval_days INTEGER NOT NULL DEFAULT 0,
                ease_factor REAL NOT NULL DEFAULT 2.5,
                repetitions INTEGER NOT NULL DEFAULT 0,
                due_at TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(profile_id, word)
            );
            CREATE INDEX IF NOT EXISTS idx_vocabulary_due ON vocabulary_items(profile_id, due_at);
            CREATE TABLE IF NOT EXISTS vocabulary_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                vocabulary_id TEXT NOT NULL REFERENCES vocabulary_items(id) ON DELETE CASCADE,
                quality INTEGER NOT NULL,
                interval_days INTEGER NOT NULL,
                reviewed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS english_assessments (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                level TEXT NOT NULL,
                score REAL NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS app_notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                level TEXT NOT NULL,
                created_at TEXT NOT NULL,
                read_at TEXT
            );
            CREATE TABLE IF NOT EXISTS interaction_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                mode TEXT NOT NULL,
                event_name TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection.execute(
            "INSERT OR IGNORE INTO user_profiles(id,display_name,preferred_language,created_at,updated_at) VALUES(?,?,?,?,?)",
            ("local", "Ученик", "ru", now, now),
        )
        connection.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(?,?)", (1, now))
        current = 1
    if current < 2:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(chats)").fetchall()}
        if "mode" not in columns:
            connection.execute(
                "ALTER TABLE chats ADD COLUMN mode TEXT NOT NULL DEFAULT 'assistant' "
                "CHECK(mode IN ('assistant','programming','english'))"
            )
        connection.execute("CREATE INDEX IF NOT EXISTS idx_chats_mode_updated ON chats(mode, updated_at DESC)")
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(?,?)", (2, now))
        current = 2
    if current < 3:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS programming_assessments (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                level TEXT NOT NULL,
                score REAL NOT NULL,
                evidence_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_programming_assessments_profile
                ON programming_assessments(profile_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS english_exercises (
                id TEXT PRIMARY KEY,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                kind TEXT NOT NULL CHECK(kind IN ('listening','pronunciation')),
                prompt_text TEXT NOT NULL,
                level TEXT NOT NULL,
                questions_json TEXT NOT NULL,
                expected_answers_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_english_exercises_profile
                ON english_exercises(profile_id, created_at DESC);
            CREATE TABLE IF NOT EXISTS english_exercise_attempts (
                id TEXT PRIMARY KEY,
                exercise_id TEXT NOT NULL REFERENCES english_exercises(id) ON DELETE CASCADE,
                profile_id TEXT NOT NULL REFERENCES user_profiles(id) ON DELETE CASCADE,
                answers_json TEXT NOT NULL,
                result_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_english_attempts_exercise
                ON english_exercise_attempts(exercise_id, created_at DESC);
            """
        )
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        connection.execute("INSERT INTO schema_migrations(version,applied_at) VALUES(?,?)", (3, now))
    connection.commit()
