from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .database import ChatStore


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class LearningRepository:
    """Learning/profile repositories sharing the exact SQLite connection with ChatStore."""

    def __init__(self, store: ChatStore, profile_id: str = "local") -> None:
        self.store = store
        self.profile_id = profile_id
        self.ensure_profile()

    def ensure_profile(self, display_name: str = "Ученик") -> None:
        now = _now()
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO user_profiles(id,display_name,preferred_language,created_at,updated_at) VALUES(?,?,?,?,?)",
                (self.profile_id, display_name, "ru", now, now),
            )

    def get_profile(self) -> dict[str, Any]:
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM user_profiles WHERE id=?", (self.profile_id,)).fetchone()
        return dict(row) if row else {}

    def update_profile(self, *, display_name: str | None = None, preferred_language: str | None = None) -> dict[str, Any]:
        current = self.get_profile()
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE user_profiles SET display_name=?,preferred_language=?,updated_at=? WHERE id=?",
                (display_name if display_name is not None else current.get("display_name", "Ученик"),
                 preferred_language if preferred_language is not None else current.get("preferred_language", "ru"),
                 _now(), self.profile_id),
            )
        return self.get_profile()

    def set_setting(self, key: str, value: Any) -> None:
        if not key or len(key) > 128:
            raise ValueError("Invalid setting key")
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO user_settings(profile_id,setting_key,value_json,updated_at) VALUES(?,?,?,?) "
                "ON CONFLICT(profile_id,setting_key) DO UPDATE SET value_json=excluded.value_json,updated_at=excluded.updated_at",
                (self.profile_id, key, _json(value), _now()),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.store.transaction() as conn:
            row = conn.execute("SELECT value_json FROM user_settings WHERE profile_id=? AND setting_key=?", (self.profile_id, key)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value_json"])
        except (json.JSONDecodeError, TypeError):
            return default

    def save_lesson(self, lesson: dict[str, Any], mode: str = "programming") -> None:
        if mode not in {"programming", "english"}:
            raise ValueError("Unsupported learning mode")
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO learning_lessons(id,mode,title,topic,level,content_json,order_index,updated_at) VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title,topic=excluded.topic,level=excluded.level,content_json=excluded.content_json,order_index=excluded.order_index,updated_at=excluded.updated_at",
                (lesson["id"], mode, lesson["title"], lesson.get("topic", "general"), lesson.get("level", "beginner"),
                 _json(lesson.get("content", {})), int(lesson.get("order_index", 0)), _now()),
            )

    def list_lessons(self, mode: str = "programming") -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            rows = conn.execute("SELECT * FROM learning_lessons WHERE mode=? ORDER BY order_index,id", (mode,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["content"] = json.loads(item.pop("content_json"))
            result.append(item)
        return result

    def save_task(self, task: dict[str, Any]) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO learning_tasks(id,lesson_id,title,description,task_json,updated_at) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET lesson_id=excluded.lesson_id,title=excluded.title,description=excluded.description,task_json=excluded.task_json,updated_at=excluded.updated_at",
                (task["id"], task["lesson_id"], task["title"], task["description"], _json(task), _now()),
            )

    def get_task(self, task_id: str) -> dict[str, Any] | None:
        with self.store.transaction() as conn:
            row = conn.execute("SELECT task_json FROM learning_tasks WHERE id=?", (task_id,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(row["task_json"])
        except (json.JSONDecodeError, TypeError):
            return None

    def save_submission(self, task_id: str, code: str, result: dict[str, Any]) -> str:
        submission_id = uuid4().hex
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO code_submissions(id,profile_id,task_id,code,status,passed,total,result_json,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (submission_id, self.profile_id, task_id, code, str(result.get("status", "error")),
                 int(result.get("passed", 0)), int(result.get("total", 0)), _json(result), _now()),
            )
        return submission_id

    def list_submissions(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if task_id:
                rows = conn.execute("SELECT * FROM code_submissions WHERE profile_id=? AND task_id=? ORDER BY created_at DESC LIMIT ?", (self.profile_id, task_id, max(1, min(500, limit)))).fetchall()
            else:
                rows = conn.execute("SELECT * FROM code_submissions WHERE profile_id=? ORDER BY created_at DESC LIMIT ?", (self.profile_id, max(1, min(500, limit)))).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["result"] = json.loads(item.pop("result_json"))
            items.append(item)
        return items

    def update_programming_progress(self, topic: str, *, completed: bool, mistake: bool, task_id: str) -> dict[str, Any]:
        now = _now()
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO programming_progress(profile_id,topic,attempts,completed,mistake_count,last_task_id,updated_at) VALUES(?,?,1,?,?,?,?) "
                "ON CONFLICT(profile_id,topic) DO UPDATE SET attempts=attempts+1,completed=MAX(completed,excluded.completed),mistake_count=mistake_count+excluded.mistake_count,last_task_id=excluded.last_task_id,updated_at=excluded.updated_at",
                (self.profile_id, topic, int(completed), int(mistake), task_id, now),
            )
        return self.get_programming_progress(topic)

    def get_programming_progress(self, topic: str | None = None) -> dict[str, Any] | list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if topic:
                row = conn.execute("SELECT * FROM programming_progress WHERE profile_id=? AND topic=?", (self.profile_id, topic)).fetchone()
                return dict(row) if row else {"topic": topic, "attempts": 0, "completed": 0, "mistake_count": 0}
            rows = conn.execute("SELECT * FROM programming_progress WHERE profile_id=? ORDER BY updated_at DESC", (self.profile_id,)).fetchall()
        return [dict(row) for row in rows]

    def save_programming_assessment(self, level: str, score: float, evidence: dict[str, Any]) -> str:
        assessment_id = uuid4().hex
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO programming_assessments(id,profile_id,level,score,evidence_json,created_at) VALUES(?,?,?,?,?,?)",
                (assessment_id, self.profile_id, level, float(score), _json(evidence), _now()),
            )
        return assessment_id

    def get_latest_programming_assessment(self) -> dict[str, Any] | None:
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM programming_assessments WHERE profile_id=? ORDER BY created_at DESC LIMIT 1",
                (self.profile_id,),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["evidence"] = json.loads(item.pop("evidence_json"))
        return item

    def record_mistake(self, mode: str, topic: str, signature: str, explanation: str) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO learner_mistakes(profile_id,mode,topic,signature,explanation,occurrences,last_seen_at) VALUES(?,?,?,?,?,1,?) "
                "ON CONFLICT(profile_id,mode,topic,signature) DO UPDATE SET explanation=excluded.explanation,occurrences=occurrences+1,last_seen_at=excluded.last_seen_at",
                (self.profile_id, mode, topic, signature[:160], explanation[:2000], _now()),
            )

    def list_mistakes(self, mode: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if mode:
                rows = conn.execute("SELECT * FROM learner_mistakes WHERE profile_id=? AND mode=? ORDER BY occurrences DESC,last_seen_at DESC LIMIT ?", (self.profile_id, mode, max(1, min(500, limit)))).fetchall()
            else:
                rows = conn.execute("SELECT * FROM learner_mistakes WHERE profile_id=? ORDER BY occurrences DESC,last_seen_at DESC LIMIT ?", (self.profile_id, max(1, min(500, limit)))).fetchall()
        return [dict(row) for row in rows]

    def save_hint(self, task_id: str, level: int, text: str) -> None:
        with self.store.transaction() as conn:
            conn.execute("INSERT INTO learning_hints(profile_id,task_id,level,hint_text,created_at) VALUES(?,?,?,?,?)", (self.profile_id, task_id, int(level), text, _now()))

    def list_hints(self, task_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if task_id:
                rows = conn.execute(
                    "SELECT id,task_id,level,hint_text,created_at FROM learning_hints "
                    "WHERE profile_id=? AND task_id=? ORDER BY id DESC LIMIT ?",
                    (self.profile_id, task_id, max(1, min(500, int(limit)))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT id,task_id,level,hint_text,created_at FROM learning_hints "
                    "WHERE profile_id=? ORDER BY id DESC LIMIT ?",
                    (self.profile_id, max(1, min(500, int(limit)))),
                ).fetchall()
        return [dict(row) for row in rows]

    def save_english_scenario(self, scenario: dict[str, Any]) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO english_scenarios(id,title,description,level,system_prompt) VALUES(?,?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title,description=excluded.description,level=excluded.level,system_prompt=excluded.system_prompt",
                (scenario["id"], scenario["title"], scenario["description"], scenario["level"], scenario["system_prompt"]),
            )

    def get_english_scenario(self, scenario_id: str) -> dict[str, Any] | None:
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM english_scenarios WHERE id=?", (scenario_id,)).fetchone()
        return dict(row) if row else None

    def start_english_session(self, scenario_id: str, level: str) -> str:
        session_id = uuid4().hex
        with self.store.transaction() as conn:
            conn.execute("INSERT INTO english_sessions(id,profile_id,scenario_id,level,started_at) VALUES(?,?,?,?,?)", (session_id, self.profile_id, scenario_id, level, _now()))
        return session_id

    def get_english_session(self, session_id: str) -> dict[str, Any] | None:
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM english_sessions WHERE id=? AND profile_id=?", (session_id, self.profile_id)
            ).fetchone()
        return dict(row) if row else None

    def finish_english_session(self, session_id: str) -> None:
        with self.store.transaction() as conn:
            conn.execute("UPDATE english_sessions SET ended_at=? WHERE id=? AND profile_id=?", (_now(), session_id, self.profile_id))

    def add_english_turn(self, session_id: str, user_text: str, tutor_text: str, corrections: list[dict[str, Any]]) -> int:
        with self.store.transaction() as conn:
            session = conn.execute("SELECT id FROM english_sessions WHERE id=? AND profile_id=?", (session_id, self.profile_id)).fetchone()
            if not session:
                raise KeyError(session_id)
            cursor = conn.execute("INSERT INTO english_turns(session_id,user_text,tutor_text,corrections_json,created_at) VALUES(?,?,?,?,?)", (session_id, user_text, tutor_text, _json(corrections), _now()))
            return int(cursor.lastrowid)

    def list_english_turns(self, session_id: str) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            rows = conn.execute("SELECT * FROM english_turns WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["corrections"] = json.loads(item.pop("corrections_json"))
            result.append(item)
        return result

    def add_vocabulary(self, word: str, translation: str, example: str = "", level: str = "A1") -> str:
        normalized = " ".join(word.strip().lower().split())
        if not normalized:
            raise ValueError("Vocabulary word cannot be empty")
        now = _now()
        item_id = uuid4().hex
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO vocabulary_items(id,profile_id,word,translation,example,level,due_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(profile_id,word) DO UPDATE SET translation=excluded.translation,example=excluded.example,level=excluded.level,updated_at=excluded.updated_at",
                (item_id, self.profile_id, normalized, translation.strip(), example.strip(), level, now, now, now),
            )
            row = conn.execute("SELECT id FROM vocabulary_items WHERE profile_id=? AND word=?", (self.profile_id, normalized)).fetchone()
            return str(row["id"])

    def list_vocabulary(self, due_only: bool = False, limit: int = 100) -> list[dict[str, Any]]:
        now = _now()
        with self.store.transaction() as conn:
            if due_only:
                rows = conn.execute("SELECT * FROM vocabulary_items WHERE profile_id=? AND due_at<=? ORDER BY due_at LIMIT ?", (self.profile_id, now, max(1, min(limit, 500)))).fetchall()
            else:
                rows = conn.execute("SELECT * FROM vocabulary_items WHERE profile_id=? ORDER BY updated_at DESC LIMIT ?", (self.profile_id, max(1, min(limit, 500)))).fetchall()
        return [dict(row) for row in rows]

    def review_vocabulary(self, vocabulary_id: str, quality: int) -> dict[str, Any]:
        if quality < 0 or quality > 5:
            raise ValueError("Review quality must be between 0 and 5")
        with self.store.transaction() as conn:
            row = conn.execute("SELECT * FROM vocabulary_items WHERE id=? AND profile_id=?", (vocabulary_id, self.profile_id)).fetchone()
            if not row:
                raise KeyError(vocabulary_id)
            repetitions = int(row["repetitions"])
            ease = float(row["ease_factor"])
            interval = int(row["interval_days"])
            if quality < 3:
                repetitions = 0
                interval = 1
            else:
                repetitions += 1
                interval = 1 if repetitions == 1 else 6 if repetitions == 2 else max(1, round(interval * ease))
                ease = max(1.3, ease + (0.1 - (5 - quality) * (0.08 + (5 - quality) * 0.02)))
            now_dt = datetime.now(timezone.utc)
            due = (now_dt + timedelta(days=interval)).isoformat(timespec="seconds")
            conn.execute("UPDATE vocabulary_items SET repetitions=?,interval_days=?,ease_factor=?,due_at=?,updated_at=? WHERE id=?", (repetitions, interval, ease, due, _now(), vocabulary_id))
            conn.execute("INSERT INTO vocabulary_reviews(vocabulary_id,quality,interval_days,reviewed_at) VALUES(?,?,?,?)", (vocabulary_id, quality, interval, _now()))
            updated = conn.execute("SELECT * FROM vocabulary_items WHERE id=?", (vocabulary_id,)).fetchone()
        return dict(updated)

    def save_english_exercise(
        self, exercise_id: str, kind: str, prompt_text: str, level: str,
        questions: list[str], expected_answers: list[str],
    ) -> str:
        if kind not in {"listening", "pronunciation"}:
            raise ValueError("Unsupported English exercise kind")
        if len(questions) != len(expected_answers) and expected_answers:
            raise ValueError("Question and answer key counts must match")
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO english_exercises(id,profile_id,kind,prompt_text,level,questions_json,expected_answers_json,created_at) "
                "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET prompt_text=excluded.prompt_text,level=excluded.level,questions_json=excluded.questions_json,expected_answers_json=excluded.expected_answers_json",
                (exercise_id, self.profile_id, kind, prompt_text[:8000], level,
                 _json(questions[:20]), _json(expected_answers[:20]), _now()),
            )
        return exercise_id

    def get_english_exercise(self, exercise_id: str) -> dict[str, Any] | None:
        with self.store.transaction() as conn:
            row = conn.execute(
                "SELECT * FROM english_exercises WHERE id=? AND profile_id=?",
                (exercise_id, self.profile_id),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["questions"] = json.loads(item.pop("questions_json"))
        item["expected_answers"] = json.loads(item.pop("expected_answers_json"))
        return item

    def list_english_exercises(self, kind: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if kind:
                rows = conn.execute(
                    "SELECT * FROM english_exercises WHERE profile_id=? AND kind=? ORDER BY created_at DESC LIMIT ?",
                    (self.profile_id, kind, max(1, min(500, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM english_exercises WHERE profile_id=? ORDER BY created_at DESC LIMIT ?",
                    (self.profile_id, max(1, min(500, limit))),
                ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["questions"] = json.loads(item.pop("questions_json"))
            item["expected_answers"] = json.loads(item.pop("expected_answers_json"))
            items.append(item)
        return items

    def record_english_exercise_attempt(
        self, exercise_id: str, answers: list[str], result: dict[str, Any],
    ) -> str:
        attempt_id = uuid4().hex
        with self.store.transaction() as conn:
            exists = conn.execute(
                "SELECT id FROM english_exercises WHERE id=? AND profile_id=?",
                (exercise_id, self.profile_id),
            ).fetchone()
            if not exists:
                raise KeyError(exercise_id)
            conn.execute(
                "INSERT INTO english_exercise_attempts(id,exercise_id,profile_id,answers_json,result_json,created_at) VALUES(?,?,?,?,?,?)",
                (attempt_id, exercise_id, self.profile_id, _json(answers[:20]), _json(result), _now()),
            )
        return attempt_id

    def list_english_exercise_attempts(self, exercise_id: str) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            rows = conn.execute(
                "SELECT * FROM english_exercise_attempts WHERE exercise_id=? AND profile_id=? ORDER BY created_at DESC",
                (exercise_id, self.profile_id),
            ).fetchall()
        items = []
        for row in rows:
            item = dict(row)
            item["answers"] = json.loads(item.pop("answers_json"))
            item["result"] = json.loads(item.pop("result_json"))
            items.append(item)
        return items

    def save_english_assessment(self, level: str, score: float, evidence: dict[str, Any]) -> str:
        assessment_id = uuid4().hex
        with self.store.transaction() as conn:
            conn.execute("INSERT INTO english_assessments(id,profile_id,level,score,evidence_json,created_at) VALUES(?,?,?,?,?,?)", (assessment_id, self.profile_id, level, float(score), _json(evidence), _now()))
        return assessment_id

    def record_event(self, mode: str, event_name: str, payload: dict[str, Any]) -> None:
        with self.store.transaction() as conn:
            conn.execute("INSERT INTO interaction_events(profile_id,mode,event_name,payload_json,created_at) VALUES(?,?,?,?,?)", (self.profile_id, mode, event_name, _json(payload), _now()))

    def list_events(
        self, *, mode: str | None = None, event_name: str | None = None, limit: int = 500,
    ) -> list[dict[str, Any]]:
        """List recent profile-owned interaction events with decoded payloads."""
        clauses = ["profile_id=?"]
        params: list[Any] = [self.profile_id]
        if mode is not None:
            if mode not in {"assistant", "programming", "english"}:
                raise ValueError("Unsupported event mode")
            clauses.append("mode=?")
            params.append(mode)
        if event_name is not None:
            if not event_name or len(event_name) > 160:
                raise ValueError("Invalid event name")
            clauses.append("event_name=?")
            params.append(event_name)
        params.append(max(1, min(int(limit), 5000)))
        query = (
            "SELECT * FROM interaction_events WHERE " + " AND ".join(clauses)
            + " ORDER BY id DESC LIMIT ?"
        )
        with self.store.transaction() as conn:
            rows = conn.execute(query, tuple(params)).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["payload"] = json.loads(item.pop("payload_json"))
            result.append(item)
        return result

    def add_notification(self, title: str, message: str, level: str = "info") -> int:
        if level not in {"info", "success", "warning", "error"}:
            raise ValueError("Unsupported notification level")
        with self.store.transaction() as conn:
            cursor = conn.execute(
                "INSERT INTO app_notifications(profile_id,title,message,level,created_at) VALUES(?,?,?,?,?)",
                (self.profile_id, title[:160], message[:2000], level, _now()),
            )
            return int(cursor.lastrowid)

    def list_notifications(self, limit: int = 50, unread_only: bool = False) -> list[dict[str, Any]]:
        with self.store.transaction() as conn:
            if unread_only:
                rows = conn.execute(
                    "SELECT * FROM app_notifications WHERE profile_id=? AND read_at IS NULL ORDER BY id DESC LIMIT ?",
                    (self.profile_id, max(1, min(500, limit))),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM app_notifications WHERE profile_id=? ORDER BY id DESC LIMIT ?",
                    (self.profile_id, max(1, min(500, limit))),
                ).fetchall()
        return [dict(row) for row in rows]

    def mark_notification_read(self, notification_id: int) -> None:
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE app_notifications SET read_at=? WHERE id=? AND profile_id=?",
                (_now(), int(notification_id), self.profile_id),
            )

    def get_english_progress(self) -> dict[str, Any]:
        with self.store.transaction() as conn:
            sessions = conn.execute(
                "SELECT COUNT(*) AS count FROM english_sessions WHERE profile_id=?", (self.profile_id,)
            ).fetchone()["count"]
            turns = conn.execute(
                "SELECT COUNT(*) AS count FROM english_turns t JOIN english_sessions s ON s.id=t.session_id WHERE s.profile_id=?",
                (self.profile_id,),
            ).fetchone()["count"]
            words = conn.execute(
                "SELECT COUNT(*) AS count FROM vocabulary_items WHERE profile_id=?", (self.profile_id,)
            ).fetchone()["count"]
            due = conn.execute(
                "SELECT COUNT(*) AS count FROM vocabulary_items WHERE profile_id=? AND due_at<=?",
                (self.profile_id, _now()),
            ).fetchone()["count"]
            latest = conn.execute(
                "SELECT level,score,created_at FROM english_assessments WHERE profile_id=? ORDER BY created_at DESC LIMIT 1",
                (self.profile_id,),
            ).fetchone()
            exercises = conn.execute(
                "SELECT COUNT(*) AS count FROM english_exercises WHERE profile_id=?", (self.profile_id,)
            ).fetchone()["count"]
            exercise_attempts = conn.execute(
                "SELECT COUNT(*) AS count FROM english_exercise_attempts WHERE profile_id=?", (self.profile_id,)
            ).fetchone()["count"]
        return {
            "sessions": int(sessions), "turns": int(turns), "vocabulary_size": int(words),
            "words_due": int(due), "exercises": int(exercises),
            "exercise_attempts": int(exercise_attempts),
            "latest_assessment": dict(latest) if latest else None,
        }

    def backup(self, destination: Path) -> Path:
        import sqlite3
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        target = sqlite3.connect(str(destination))
        try:
            with self.store.transaction() as conn:
                conn.backup(target)
        finally:
            target.close()
        return destination
