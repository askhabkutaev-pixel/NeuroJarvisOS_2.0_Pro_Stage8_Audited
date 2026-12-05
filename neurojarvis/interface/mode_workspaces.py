from __future__ import annotations

import logging
import io
import threading
import wave
from typing import Any, Callable

from PyQt5.QtCore import Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QWidget, QFrame, QLabel, QPushButton, QVBoxLayout, QHBoxLayout,
    QSplitter, QListWidget, QListWidgetItem, QTextEdit, QComboBox,
    QPlainTextEdit, QTabWidget, QProgressBar, QMessageBox, QSizePolicy, QFileDialog, QLineEdit,
)

log = logging.getLogger(__name__)


class ServiceWorker(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, callback: Callable[[], Any], parent=None, cancel_callback: Callable[[], None] | None = None):
        super().__init__(parent)
        self.callback = callback
        self.cancel_callback = cancel_callback
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()
        if self.cancel_callback is not None:
            try:
                self.cancel_callback()
            except Exception:
                log.exception("Service worker cancellation callback failed")

    def run(self):
        try:
            if self._stop_event.is_set():
                return
            self.succeeded.emit(self.callback())
        except Exception as exc:
            log.exception("Learning service request failed")
            self.failed.emit(f"{type(exc).__name__}: {exc}")



class AudioPlaybackWorker(QThread):
    failed = pyqtSignal(str)
    started_playback = pyqtSignal()
    finished_playback = pyqtSignal()

    def __init__(self, audio: bytes, parent=None, volume: float = 0.85):
        super().__init__(parent)
        self.audio = bytes(audio)
        self.volume = max(0.0, min(float(volume), 1.0))
        self._stop_event = threading.Event()

    def stop(self):
        self._stop_event.set()
        try:
            import winsound
            winsound.PlaySound(None, winsound.SND_PURGE)
        except Exception:
            pass

    def run(self):
        try:
            import winsound
            audio = self.audio
            if self.volume < 0.999:
                try:
                    import numpy as np
                    with wave.open(io.BytesIO(audio), "rb") as wav:
                        channels, width, rate, frames, compression, _ = wav.getparams()
                        raw = wav.readframes(frames)
                    if compression == "NONE" and width in (1, 2, 4):
                        dtype = {1: np.uint8, 2: np.int16, 4: np.int32}[width]
                        samples = np.frombuffer(raw, dtype=dtype).astype(np.float32)
                        if width == 1:
                            samples = (samples - 128.0) * self.volume + 128.0
                        else:
                            samples *= self.volume
                        samples = np.clip(samples, 0, 255) if width == 1 else np.clip(
                            samples, np.iinfo(dtype).min, np.iinfo(dtype).max
                        )
                        payload = samples.astype(dtype).tobytes()
                        output = io.BytesIO()
                        with wave.open(output, "wb") as writer:
                            writer.setnchannels(channels)
                            writer.setsampwidth(width)
                            writer.setframerate(rate)
                            writer.writeframes(payload)
                        audio = output.getvalue()
                except Exception:
                    log.debug("Could not apply English playback volume; using original WAV", exc_info=True)
            if not self._stop_event.is_set():
                self.started_playback.emit()
                # SND_MEMORY playback is synchronous; isolate it on this worker thread.
                winsound.PlaySound(audio, winsound.SND_MEMORY)
            self.finished_playback.emit()
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            self.finished_playback.emit()

def glass_card(title: str, subtitle: str = "") -> tuple[QFrame, QVBoxLayout]:
    frame = QFrame()
    frame.setObjectName("GlassCard")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 14, 16, 14)
    layout.setSpacing(9)
    heading = QLabel(title)
    heading.setStyleSheet("font-size:15px;font-weight:700;color:#F1EDFF;")
    layout.addWidget(heading)
    if subtitle:
        label = QLabel(subtitle)
        label.setObjectName("Muted")
        label.setWordWrap(True)
        layout.addWidget(label)
    return frame, layout


class ProgrammingWorkspace(QWidget):
    """Functional Python learning workspace backed by ProgrammingModeService."""

    def __init__(self, app_context, notify: Callable[[str, str], None], parent=None):
        super().__init__(parent)
        self.ctx = app_context
        self.notify = notify
        self._worker: ServiceWorker | None = None
        self._tasks: list[dict[str, Any]] = []
        self._selected_task: dict[str, Any] | None = None
        self._hint_level = 0
        self._build()
        self.refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 8, 2, 2)
        root.setSpacing(12)

        heading = QHBoxLayout()
        title_box = QVBoxLayout()
        title = QLabel("Programming Studio")
        title.setStyleSheet("font-size:25px;font-weight:750;color:#F5F1FF;")
        sub = QLabel("Изучай Python через короткие уроки, практику и обратную связь наставника.")
        sub.setObjectName("Muted")
        title_box.addWidget(title)
        title_box.addWidget(sub)
        heading.addLayout(title_box, 1)
        self.progress_label = QLabel("Загрузка прогресса…")
        self.progress_label.setObjectName("ModeBadge")
        heading.addWidget(self.progress_label, 0, Qt.AlignRight | Qt.AlignVCenter)
        root.addLayout(heading)

        stats = QHBoxLayout()
        self.stat_lessons = QLabel("— уроков")
        self.stat_tasks = QLabel("— задач")
        self.stat_achievements = QLabel("Достижения: —")
        for text in (self.stat_lessons, self.stat_tasks, self.stat_achievements):
            card, layout = glass_card(text)
            layout.setContentsMargins(12, 10, 12, 10)
            stats.addWidget(card, 1)
        root.addLayout(stats)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 6, 0)
        lesson_card, lesson_layout = glass_card("Учебный маршрут", "Выбери тему, затем практическое задание.")
        self.lesson_list = QListWidget()
        self.lesson_list.setMinimumWidth(210)
        self.lesson_list.currentItemChanged.connect(self._lesson_changed)
        lesson_layout.addWidget(self.lesson_list, 1)
        task_caption = QLabel("ПРАКТИКА")
        task_caption.setObjectName("Eyebrow")
        lesson_layout.addWidget(task_caption)
        self.task_list = QListWidget()
        self.task_list.setMaximumHeight(190)
        self.task_list.currentItemChanged.connect(self._task_changed)
        lesson_layout.addWidget(self.task_list)
        left_layout.addWidget(lesson_card, 1)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(6, 0, 0, 0)
        self.task_title = QLabel("Выбери задание")
        self.task_title.setStyleSheet("font-size:18px;font-weight:700;color:#F5F1FF;")
        self.task_description = QLabel("Описание задания появится здесь.")
        self.task_description.setWordWrap(True)
        self.task_description.setObjectName("Muted")
        right_layout.addWidget(self.task_title)
        right_layout.addWidget(self.task_description)
        self.lesson_content = QTextEdit()
        self.lesson_content.setReadOnly(True)
        self.lesson_content.setMaximumHeight(150)
        self.lesson_content.setPlaceholderText("Теория выбранного урока появится здесь.")
        self.lesson_content.setObjectName("LessonTheory")
        right_layout.addWidget(self.lesson_content)

        self.editor = QPlainTextEdit()
        self.editor.setObjectName("CodeEditor")
        self.editor.setPlaceholderText("# Напиши решение на Python…")
        self.editor.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.editor.setMinimumHeight(230)
        self.editor.setStyleSheet(
            "QPlainTextEdit#CodeEditor{background:#090D18;color:#DCE7FF;border:1px solid #39415E;"
            "border-radius:13px;padding:13px;font-family:Consolas,monospace;font-size:13px;}"
        )
        right_layout.addWidget(self.editor, 3)

        actions = QHBoxLayout()
        self.check_button = QPushButton("▶  Проверить решение")
        self.check_button.setObjectName("Primary")
        self.check_button.clicked.connect(self.check_solution)
        self.hint_button = QPushButton("✦  Подсказка")
        self.hint_button.setObjectName("Ghost")
        self.hint_button.clicked.connect(self.request_hint)
        self.mentor_button = QPushButton("Наставник")
        self.mentor_button.setObjectName("Ghost")
        self.mentor_button.clicked.connect(self.ask_mentor)
        actions.addWidget(self.check_button)
        actions.addWidget(self.hint_button)
        actions.addWidget(self.mentor_button)
        right_layout.addLayout(actions)

        self.result_tabs = QTabWidget()
        self.test_output = QTextEdit()
        self.test_output.setReadOnly(True)
        self.test_output.setPlaceholderText("Результаты тестов появятся после проверки.")
        self.mentor_output = QTextEdit()
        self.mentor_output.setReadOnly(True)
        self.mentor_output.setPlaceholderText("Здесь будут подсказки и рекомендации наставника.")
        self.history_output = QTextEdit()
        self.history_output.setReadOnly(True)
        self.history_output.setPlaceholderText("Здесь сохраняется история отправленных решений.")
        self.result_tabs.addTab(self.test_output, "Тесты")
        self.result_tabs.addTab(self.mentor_output, "Наставник")
        self.result_tabs.addTab(self.history_output, "История решений")
        self.result_tabs.setMaximumHeight(190)
        right_layout.addWidget(self.result_tabs, 2)
        splitter.addWidget(right)
        splitter.setSizes([280, 760])
        root.addWidget(splitter, 1)

    def refresh(self):
        if not self.ctx:
            self.notify("Backend обучения не подключён.", "error")
            return
        try:
            path = self.ctx.programming.get_learning_path()
            lessons = path or self.ctx.programming.list_lessons()
            self.lesson_list.clear()
            status_labels = {"completed": "✓", "next": "→", "locked": "🔒"}
            for lesson in lessons:
                status = str(lesson.get("status", "next"))
                marker = status_labels.get(status, "•")
                item = QListWidgetItem(f"{marker}  {lesson.get('title', lesson.get('id', 'Урок'))}")
                item.setData(Qt.UserRole, lesson.get("id"))
                item.setData(Qt.UserRole + 1, status)
                if status == "locked":
                    item.setFlags(item.flags() & ~Qt.ItemIsEnabled)
                    item.setToolTip("Сначала заверши предыдущую тему, чтобы открыть этот урок.")
                elif status == "completed":
                    item.setToolTip("Тема завершена. Её можно повторить.")
                else:
                    item.setToolTip("Следующий урок в твоём учебном маршруте.")
                self.lesson_list.addItem(item)
            progress = self.ctx.programming.get_progress()
            self.progress_label.setText(
                f"{progress.get('completed_topics', 0)} тем завершено · {progress.get('attempts', 0)} попыток"
            )
            self.stat_lessons.setText(f"{len(lessons)} уроков")
            self.stat_tasks.setText(f"{len(self.ctx.programming.list_tasks())} задач")
            unlocked = sum(1 for item in progress.get("achievements", []) if item.get("unlocked"))
            total_achievements = len(progress.get("achievements", []))
            self.stat_achievements.setText(f"{unlocked}/{total_achievements} достижений")
            self._refresh_submission_history()
            if self.lesson_list.count():
                self.lesson_list.setCurrentRow(0)
        except Exception as exc:
            self.notify(f"Не удалось загрузить Python-курс: {exc}", "error")

    def _lesson_changed(self, current, previous=None):
        if current is None:
            return
        lesson_id = current.data(Qt.UserRole)
        try:
            lesson = self.ctx.programming.get_lesson(lesson_id) or {}
            content = lesson.get("content") or {}
            objectives = content.get("objectives") or []
            theory = [str(content.get("summary", "")), "", str(content.get("explanation", ""))]
            if objectives:
                theory.extend(["", "Цели урока:", *(f"• {item}" for item in objectives)])
            if content.get("example"):
                theory.extend(["", "Пример кода:", str(content["example"])])
            self.lesson_content.setPlainText("\n".join(part for part in theory if part is not None))
            self._refresh_submission_history()
            tasks = self.ctx.programming.list_tasks(lesson_id)
            self._tasks = tasks
            self.task_list.clear()
            for task in tasks:
                item = QListWidgetItem(f"{task['title']}  ·  {'★' * max(1, int(task.get('difficulty', 1)))}")
                item.setData(Qt.UserRole, task["id"])
                self.task_list.addItem(item)
            if self.task_list.count():
                self.task_list.setCurrentRow(0)
        except Exception as exc:
            self.notify(f"Не удалось загрузить задания: {exc}", "error")

    def _task_changed(self, current, previous=None):
        if current is None:
            return
        task_id = current.data(Qt.UserRole)
        task = next((t for t in self._tasks if t["id"] == task_id), None)
        if not task:
            return
        self._selected_task = task
        self._hint_level = 0
        self.task_title.setText(task["title"])
        self.task_description.setText(task["description"])
        self.editor.setPlainText(task.get("starter_code", ""))
        self.test_output.clear()
        self.mentor_output.clear()

    def _refresh_submission_history(self, task_id: str | None = None):
        try:
            records = self.ctx.programming.submission_history(task_id, limit=20)
            lines = []
            for item in records:
                result = item.get("result") or {}
                lines.append(
                    f"{item.get('created_at', '')} · {result.get('status', item.get('status', 'unknown'))} "
                    f"({result.get('passed', item.get('passed', 0))}/{result.get('total', item.get('total', 0))})"
                )
                lines.append(str(item.get("code", ""))[:5000])
                lines.append("─" * 28)
            self.history_output.setPlainText("\n".join(lines) if lines else "Пока нет сохранённых решений.")
        except Exception as exc:
            log.warning("Could not load programming submission history: %s", exc)
            self.history_output.setPlainText("История решений временно недоступна.")

    def _run_async(self, callback, on_success):
        if self._worker and self._worker.isRunning():
            self.notify("Предыдущая операция ещё выполняется.", "warning")
            return
        self.check_button.setEnabled(False)
        self.hint_button.setEnabled(False)
        self.mentor_button.setEnabled(False)
        self._worker = ServiceWorker(callback, self)
        self._worker.succeeded.connect(on_success)
        self._worker.failed.connect(self._on_failure)
        worker = self._worker
        worker.finished.connect(self._on_finished)
        worker.finished.connect(lambda current=worker: self._release_worker(current))
        worker.start()

    def _release_worker(self, worker):
        if self._worker is worker:
            self._worker = None
        worker.deleteLater()

    def _on_finished(self):
        self.check_button.setEnabled(True)
        self.hint_button.setEnabled(True)
        self.mentor_button.setEnabled(True)

    def _on_failure(self, error):
        self.notify(f"Ошибка учебного сервиса: {error}", "error")

    def check_solution(self):
        if not self._selected_task:
            self.notify("Сначала выбери задание.", "warning")
            return
        code = self.editor.toPlainText()
        task_id = self._selected_task["id"]
        self.test_output.setPlainText("Выполняется изолированная проверка…")
        self._run_async(
            lambda: self.ctx.programming.submit(task_id, code),
            self._show_evaluation,
        )

    def _show_evaluation(self, result):
        lines = [f"Статус: {result.get('status')}", f"Пройдено: {result.get('passed')}/{result.get('total')}"]
        if result.get("sandbox"):
            lines.append(f"Среда: {result['sandbox']}")
        if result.get("error"):
            lines.append(f"Ошибка: {result['error']}")
        for test in result.get("tests", []):
            lines.append("")
            lines.append(f"{'✓' if test.get('status') == 'passed' else '✕'} {test.get('name', test.get('id'))}")
            lines.append(f"Ожидалось: {test.get('expected', '')}")
            lines.append(f"Получено: {test.get('actual', '')}")
            if test.get("error"):
                lines.append(f"Ошибка: {test['error']}")
        self.test_output.setPlainText("\n".join(lines))
        self.mentor_output.setPlainText(result.get("mentor_feedback", ""))
        self.result_tabs.setCurrentIndex(0)
        if self._selected_task:
            self._refresh_submission_history(self._selected_task["id"])
        self.notify("Проверка завершена." if result.get("status") == "passed" else "Проверка завершена: есть замечания или sandbox недоступен.", "success" if result.get("status") == "passed" else "warning")

    def request_hint(self):
        if not self._selected_task:
            self.notify("Сначала выбери задание.", "warning")
            return
        task_id = self._selected_task["id"]
        self._run_async(lambda: self.ctx.programming.hint(task_id, self._hint_level), self._show_hint)

    def _show_hint(self, result):
        self._hint_level = int(result.get("level", self._hint_level + 1))
        self.mentor_output.append(f"Подсказка {self._hint_level}: {result.get('text', result)}")
        self.result_tabs.setCurrentIndex(1)

    def ask_mentor(self):
        if not self._selected_task:
            self.notify("Сначала выбери задание.", "warning")
            return
        task_id = self._selected_task["id"]
        code = self.editor.toPlainText()
        self._run_async(lambda: self.ctx.programming.mentor_message(task_id, code), self._show_mentor)

    def _show_mentor(self, text):
        self.mentor_output.setPlainText(str(text))
        self.result_tabs.setCurrentIndex(1)

    def show_voice_exchange(self, question: str, answer: str) -> None:
        """Render a mode-routed voice question and its mentor response."""
        self.mentor_output.append(f"<b>Голосовой вопрос:</b> {self._escape_text(question)}")
        self.mentor_output.append(f"<b>Наставник:</b> {self._escape_text(answer)}")
        self.result_tabs.setCurrentIndex(1)

    @staticmethod
    def _escape_text(value: str) -> str:
        return (str(value).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&#39;"))


class EnglishWorkspace(QWidget):
    """English practice UI with scenario sessions, text turns and vocabulary."""

    voice_turn_finished = pyqtSignal(bool, str)
    voice_speech_started = pyqtSignal()
    voice_speech_finished = pyqtSignal()

    def __init__(self, app_context, notify: Callable[[str, str], None], parent=None):
        super().__init__(parent)
        self.ctx = app_context
        self.notify = notify
        self._worker: ServiceWorker | None = None
        self._session_id: str | None = None
        self._last_audio: bytes | None = None
        self._playback_worker: AudioPlaybackWorker | None = None
        self._last_listening_audio: bytes | None = None
        self._listening_exercise_id: str | None = None
        self._scenario_id = "introductions"
        self._level = "A1"
        self._build()
        self.refresh()

    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(2, 8, 2, 2)
        root.setSpacing(12)
        head = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("English Immersion")
        title.setStyleSheet("font-size:25px;font-weight:750;color:#F5F1FF;")
        subtitle = QLabel("Практикуй живые ситуации. Получай мягкие исправления и расширяй словарь.")
        subtitle.setObjectName("Muted")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        head.addLayout(titles, 1)
        self.level_badge = QLabel("CEFR · A1")
        self.level_badge.setObjectName("ModeBadge")
        head.addWidget(self.level_badge)
        root.addLayout(head)

        controls = QHBoxLayout()
        self.scenario_combo = QComboBox()
        self.level_combo = QComboBox()
        self.level_combo.addItems(["A1", "A2", "B1", "B2", "C1"])
        self.level_combo.currentTextChanged.connect(self._level_changed)
        self.start_button = QPushButton("Начать практику")
        self.start_button.setObjectName("Primary")
        self.start_button.clicked.connect(self.start_session)
        self.end_button = QPushButton("Завершить")
        self.end_button.setObjectName("Ghost")
        self.end_button.clicked.connect(self.finish_session)
        controls.addWidget(QLabel("Сценарий"))
        controls.addWidget(self.scenario_combo, 1)
        controls.addWidget(QLabel("Уровень"))
        controls.addWidget(self.level_combo)
        controls.addWidget(self.start_button)
        controls.addWidget(self.end_button)
        root.addLayout(controls)

        split = QSplitter(Qt.Horizontal)
        conversation_card, conv_layout = glass_card("Разговорная практика", "Отвечай на английском — наставник поддерживает естественный диалог.")
        self.dialogue = QTextEdit()
        self.dialogue.setReadOnly(True)
        self.dialogue.setPlaceholderText("Начни сценарий, чтобы открыть разговор.")
        conv_layout.addWidget(self.dialogue, 1)
        self.reply_input = QTextEdit()
        self.reply_input.setMaximumHeight(88)
        self.reply_input.setPlaceholderText("Write your reply in English…")
        conv_layout.addWidget(self.reply_input)
        send_row = QHBoxLayout()
        self.send_button = QPushButton("Отправить ответ  ➤")
        self.send_button.setObjectName("Primary")
        self.send_button.clicked.connect(self.send_reply)
        self.assess_button = QPushButton("Оценить уровень")
        self.assess_button.setObjectName("Ghost")
        self.assess_button.clicked.connect(self.assess_level)
        self.voice_file_button = QPushButton("Аудиофайл WAV")
        self.voice_file_button.setObjectName("Ghost")
        self.voice_file_button.setToolTip("Отправить WAV-запись через настроенную English STT-модель")
        self.voice_file_button.clicked.connect(self.send_voice_file)
        self.play_voice_button = QPushButton("▶ Озвучить ответ")
        self.play_voice_button.setObjectName("Ghost")
        self.play_voice_button.setEnabled(False)
        self.play_voice_button.clicked.connect(self.play_last_voice_reply)
        send_row.addWidget(self.send_button)
        send_row.addWidget(self.voice_file_button)
        send_row.addWidget(self.play_voice_button)
        send_row.addWidget(self.assess_button)
        conv_layout.addLayout(send_row)
        split.addWidget(conversation_card)

        side = QWidget()
        side_layout = QVBoxLayout(side)
        side_layout.setContentsMargins(6, 0, 0, 0)
        self.side_tabs = QTabWidget()
        side_layout.addWidget(self.side_tabs, 1)
        vocabulary_card, vocab_layout = glass_card("Мой словарь", "Сохраняй полезные выражения из практики.")
        self.vocab_list = QListWidget()
        vocab_layout.addWidget(self.vocab_list)
        self.word_input = QTextEdit()
        self.word_input.setMaximumHeight(56)
        self.word_input.setPlaceholderText("word — перевод")
        vocab_layout.addWidget(self.word_input)
        self.add_word_button = QPushButton("＋ Добавить слово")
        self.add_word_button.setObjectName("Ghost")
        self.add_word_button.clicked.connect(self.add_word)
        vocab_layout.addWidget(self.add_word_button)
        self.side_tabs.addTab(vocabulary_card, "Словарь")

        course_card, course_layout = glass_card(
            "Последовательный курс English",
            "Пять коротких учебных модулей от A1 до C1. Следующий уровень открывается после предыдущего.",
        )
        self.course_progress_label = QLabel("Прогресс курса: 0/5")
        self.course_progress_label.setObjectName("Muted")
        course_layout.addWidget(self.course_progress_label)
        self.course_lesson_combo = QComboBox()
        self.course_lesson_combo.currentIndexChanged.connect(self._load_selected_course_lesson)
        course_layout.addWidget(self.course_lesson_combo)
        self.course_lesson_content = QTextEdit()
        self.course_lesson_content.setReadOnly(True)
        self.course_lesson_content.setMinimumHeight(190)
        self.course_lesson_content.setMaximumHeight(260)
        self.course_lesson_content.setPlaceholderText("Выбери урок, чтобы увидеть правило и задание.")
        course_layout.addWidget(self.course_lesson_content)
        self.course_answer = QLineEdit()
        self.course_answer.setPlaceholderText("Your answer in English…")
        course_layout.addWidget(self.course_answer)
        self.course_submit_button = QPushButton("Проверить ответ")
        self.course_submit_button.setObjectName("Primary")
        self.course_submit_button.clicked.connect(self.submit_course_answer)
        course_layout.addWidget(self.course_submit_button)
        self.course_feedback = QLabel("Выбери доступный урок и выполни задание.")
        self.course_feedback.setWordWrap(True)
        self.course_feedback.setObjectName("Muted")
        course_layout.addWidget(self.course_feedback)
        self.side_tabs.addTab(course_card, "Курс")

        self.correction_card, self.correction_layout = glass_card("Обратная связь")
        self.correction_text = QLabel("После ответа здесь появятся исправления и объяснения.")
        self.correction_text.setWordWrap(True)
        self.correction_text.setObjectName("Muted")
        self.correction_layout.addWidget(self.correction_text)
        self.side_tabs.addTab(self.correction_card, "Ошибки")

        practice_card, practice_layout = glass_card(
            "Аудирование и произношение",
            "Аудиоупражнения используют отдельный английский STT/TTS-провайдер. Русская голосовая модель не подменяет английскую.",
        )
        self.listening_button = QPushButton("Создать аудирование")
        self.listening_button.setObjectName("Ghost")
        self.listening_button.clicked.connect(self.start_listening_exercise)
        practice_layout.addWidget(self.listening_button)
        self.listening_play_button = QPushButton("▶ Воспроизвести английское аудио")
        self.listening_play_button.setObjectName("Ghost")
        self.listening_play_button.setEnabled(False)
        self.listening_play_button.clicked.connect(self.play_listening_audio)
        practice_layout.addWidget(self.listening_play_button)
        self.listening_answer = QLineEdit()
        self.listening_answer.setPlaceholderText("Ответь на вопрос по аудио…")
        practice_layout.addWidget(self.listening_answer)
        self.listening_check_button = QPushButton("Проверить ответ")
        self.listening_check_button.setObjectName("Ghost")
        self.listening_check_button.setEnabled(False)
        self.listening_check_button.clicked.connect(self.check_listening_answer)
        practice_layout.addWidget(self.listening_check_button)
        self.listening_feedback = QLabel("Аудиоупражнение ещё не создано.")
        self.listening_feedback.setWordWrap(True)
        self.listening_feedback.setObjectName("Muted")
        practice_layout.addWidget(self.listening_feedback)

        self.pronunciation_target = QLineEdit()
        self.pronunciation_target.setPlaceholderText("Текст фразы для произношения на английском")
        practice_layout.addWidget(self.pronunciation_target)
        self.pronunciation_button = QPushButton("Выбрать WAV и оценить произношение")
        self.pronunciation_button.setObjectName("Ghost")
        self.pronunciation_button.clicked.connect(self.assess_pronunciation)
        practice_layout.addWidget(self.pronunciation_button)
        self.pronunciation_feedback = QLabel("Нужна настроенная английская STT-модель Vosk.")
        self.pronunciation_feedback.setWordWrap(True)
        self.pronunciation_feedback.setObjectName("Muted")
        practice_layout.addWidget(self.pronunciation_feedback)
        self.side_tabs.addTab(practice_card, "Аудио")
        split.addWidget(side)
        split.setSizes([700, 300])
        root.addWidget(split, 1)

    def refresh(self):
        try:
            self._refresh_scenarios()
            progress = self.ctx.english.get_progress()
            latest = progress.get("latest_assessment") or {}
            self.level_badge.setText(f"CEFR · {latest.get('level', 'A1')}")
            self._refresh_vocabulary()
            self._refresh_course_lessons()
        except Exception as exc:
            self.notify(f"Не удалось загрузить English Mode: {exc}", "error")

    def _refresh_vocabulary(self):
        self.vocab_list.clear()
        for word in self.ctx.english.list_vocabulary(limit=80):
            self.vocab_list.addItem(f"{word.get('word')} — {word.get('translation')}")

    def _refresh_scenarios(self, preferred_id: str | None = None):
        selected_id = preferred_id or self.scenario_combo.currentData() or self._scenario_id
        scenarios = self.ctx.english.list_scenarios(self._level)
        self.scenario_combo.blockSignals(True)
        try:
            self.scenario_combo.clear()
            for item in scenarios:
                self.scenario_combo.addItem(item.get("title", item["id"]), item["id"])
            index = self.scenario_combo.findData(selected_id)
            if index < 0 and self.scenario_combo.count():
                index = 0
            if index >= 0:
                self.scenario_combo.setCurrentIndex(index)
            self._scenario_id = self.scenario_combo.currentData() or "introductions"
        finally:
            self.scenario_combo.blockSignals(False)

    def _level_changed(self, level):
        self._level = level
        self.level_badge.setText(f"CEFR · {level}")
        self._refresh_scenarios()
        self._refresh_course_lessons()

    def _refresh_course_lessons(self, preferred_id: str | None = None):
        lessons = self.ctx.english.list_course_lessons(self._level)
        progress = self.ctx.english.get_progress().get("course", {})
        self.course_progress_label.setText(
            f"Прогресс курса: {progress.get('lessons_completed', 0)}/"
            f"{progress.get('lessons_total', 0)} · попыток: {progress.get('attempts', 0)}"
        )
        selected = preferred_id or self.course_lesson_combo.currentData()
        self.course_lesson_combo.blockSignals(True)
        try:
            self.course_lesson_combo.clear()
            status_labels = {"next": "Доступен", "completed": "Завершён", "locked": "Закрыт"}
            for item in lessons:
                label = f"{item['title']} · {status_labels.get(item['status'], item['status'])}"
                self.course_lesson_combo.addItem(label, item["id"])
            index = self.course_lesson_combo.findData(selected)
            if index < 0:
                index = next((i for i, item in enumerate(lessons) if item["status"] == "next"), 0)
            if 0 <= index < self.course_lesson_combo.count():
                self.course_lesson_combo.setCurrentIndex(index)
        finally:
            self.course_lesson_combo.blockSignals(False)
        self._load_selected_course_lesson()

    def _load_selected_course_lesson(self, *_):
        lesson_id = self.course_lesson_combo.currentData()
        if not lesson_id:
            self.course_lesson_content.setPlainText("Для выбранного уровня пока нет уроков.")
            self.course_submit_button.setEnabled(False)
            return
        lesson = self.ctx.english.get_course_lesson(str(lesson_id))
        if not lesson:
            self.course_lesson_content.setPlainText("Урок не найден.")
            self.course_submit_button.setEnabled(False)
            return
        content = lesson.get("content") or {}
        sections = [
            lesson.get("title", "Урок"),
            content.get("summary", ""),
            "Правило:", content.get("grammar", ""),
            content.get("explanation", ""),
            "Слова:", ", ".join(content.get("vocabulary", [])),
            "Задание:", content.get("prompt", ""),
        ]
        self.course_lesson_content.setPlainText("\n\n".join(part for part in sections if part))
        status = next((item["status"] for item in self.ctx.english.list_course_lessons(self._level)
                       if item["id"] == lesson_id), "locked")
        self.course_submit_button.setEnabled(status == "next")
        self.course_feedback.setText(
            "Урок завершён. Можешь повторить правило." if status == "completed" else
            "Сначала заверши предыдущие уроки." if status == "locked" else
            "Введи ответ и нажми «Проверить ответ»."
        )

    def submit_course_answer(self):
        lesson_id = self.course_lesson_combo.currentData()
        answer = self.course_answer.text().strip()
        if not lesson_id or not answer:
            self.notify("Выбери доступный урок и введи ответ.", "warning")
            return
        self.course_submit_button.setEnabled(False)
        started = self._start_english_worker(
            lambda: self.ctx.english.submit_course_answer(str(lesson_id), answer),
            self._show_course_result,
        )
        if not started:
            self.course_submit_button.setEnabled(True)

    def _show_course_result(self, result):
        self.course_feedback.setText(result.get("feedback", "Ответ проверен."))
        if result.get("passed"):
            self.course_answer.clear()
            self.notify("Урок English завершён. Прогресс сохранён.", "success")
            current_lessons = self.ctx.english.list_course_lessons(self._level)
            next_id = next((item["id"] for item in current_lessons if item["status"] == "next"), None)
            self._refresh_course_lessons(preferred_id=next_id)
        else:
            self.course_submit_button.setEnabled(True)
            self.notify("Попробуй ещё раз — правило доступно выше.", "info")

    def start_session(self):
        if self._session_id:
            self.finish_session()
        self._scenario_id = self.scenario_combo.currentData() or "introductions"
        try:
            self._session_id = self.ctx.english.start_conversation(self._scenario_id, self._level)
            self.dialogue.clear()
            self.dialogue.append(f"<b>NeuroJarvis</b><br>Let's begin: {self.scenario_combo.currentText()}.")
            self.notify("Разговор начат.", "success")
        except Exception as exc:
            self.notify(f"Не удалось начать разговор: {exc}", "error")

    def finish_session(self):
        if self._session_id:
            try:
                self.ctx.english.finish_conversation(self._session_id)
            except Exception as exc:
                self.notify(f"Не удалось завершить разговор: {exc}", "error")
            self._session_id = None
            self.notify("Сессия завершена.", "success")

    def send_reply(self):
        text = self.reply_input.toPlainText().strip()
        if not text:
            self.notify("Напиши ответ на английском.", "warning")
            return
        self._submit_text(text, voice=False)
        self.reply_input.clear()

    def submit_voice_text(self, transcript: str) -> None:
        """Route a live English Vosk transcript through the active tutor session."""
        text = str(transcript).strip()
        if not text:
            return
        if not self._session_id:
            self.start_session()
        if not self._session_id:
            self.notify("Не удалось открыть разговорную сессию.", "error")
            return
        self._submit_text(text, voice=True)

    def _submit_text(self, text: str, *, voice: bool) -> None:
        if self._worker and self._worker.isRunning():
            message = "Наставник ещё формирует предыдущий ответ."
            self.notify(message, "warning")
            if voice:
                self.voice_turn_finished.emit(False, message)
            return
        if not self._session_id:
            message = "Сначала начни разговор."
            self.notify(message, "warning")
            if voice:
                self.voice_turn_finished.emit(False, message)
            return
        self.send_button.setEnabled(False)

        def process_turn():
            result = self.ctx.english.send_message(
                self._session_id, self._scenario_id, self._level, text
            )
            if voice:
                audio_result = (
                    self.ctx.english.synthesize_audio(result.get("tutor_text", ""))
                    if getattr(self.ctx.config, "voice_output_enabled", False)
                    else {"status": "disabled", "message": "Голосовой вывод отключён в настройках.", "audio": None}
                )
                result.update({
                    "status": "completed",
                    "transcript": text,
                    "audio": audio_result.get("audio"),
                    "audio_status": audio_result.get("message", ""),
                    "tts_status": audio_result.get("status", "unavailable"),
                })
            return result

        self._worker = ServiceWorker(
            process_turn, self, cancel_callback=self.ctx.ai_core.cancel,
        )
        self._worker.succeeded.connect(self._show_voice_turn if voice else self._show_turn)
        self._worker.failed.connect(self._on_failure)
        worker = self._worker
        worker.finished.connect(lambda: self.send_button.setEnabled(True))
        worker.finished.connect(lambda current=worker: self._release_service_worker(current))
        worker.start()
        origin = "You · voice" if voice else "You"
        self.dialogue.append(f"<p style='color:#A8C6FF'><b>{origin}</b><br>{self._escape(text)}</p>")

    @staticmethod
    def _escape(value):
        return (value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                .replace('"', "&quot;").replace("'", "&#39;"))

    def _show_turn(self, result):
        source_note = ""
        if result.get("response_source") == "offline_fallback":
            source_note = "<small>Локальный резервный ответ: AI-провайдер сейчас недоступен.</small><br>"
        self.dialogue.append(
            f"<p style='color:#D8C8FF'><b>NeuroJarvis</b><br>{source_note}{self._escape(result.get('tutor_text', ''))}</p>"
        )
        corrections = result.get("corrections", [])
        if corrections:
            self.correction_text.setText("\n\n".join(
                f"{item['original']} → {item['correction']}\n{item['explanation']}" for item in corrections
            ))
        else:
            self.correction_text.setText("Хорошая работа. Продолжай диалог — я буду отмечать полезные улучшения.")
        self.dialogue.moveCursor(self.dialogue.textCursor().End)

    def send_voice_file(self):
        if self._worker and self._worker.isRunning():
            self.notify("Предыдущая операция ещё выполняется.", "warning")
            return
        if not self._session_id:
            self.notify("Сначала начни разговор.", "warning")
            return
        audio_path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать английскую аудиозапись", "", "WAV audio (*.wav)"
        )
        if not audio_path:
            return
        self.voice_file_button.setEnabled(False)
        self._worker = ServiceWorker(
            lambda: self.ctx.english.send_voice_message(
                self._session_id, self._scenario_id, self._level, audio_path
            ), self,
        )
        self._worker.succeeded.connect(self._show_voice_turn)
        self._worker.failed.connect(self._on_failure)
        worker = self._worker
        worker.finished.connect(lambda: self.voice_file_button.setEnabled(True))
        worker.finished.connect(lambda current=worker: self._release_service_worker(current))
        worker.start()
        self.notify("Аудиозапись отправлена на распознавание.", "info")

    def _show_voice_turn(self, result):
        if result.get("status") != "completed":
            message = result.get("message", result.get("audio_status", "Распознавание недоступно."))
            self.notify(message, "warning")
            self.voice_turn_finished.emit(False, str(message))
            return
        self.dialogue.append(f"<p style='color:#A8C6FF'><b>You · voice</b><br>{self._escape(result.get('transcript', ''))}</p>")
        self._show_turn(result)
        audio = result.get("audio")
        if isinstance(audio, (bytes, bytearray)) and audio:
            self._last_audio = bytes(audio)
            self.play_voice_button.setEnabled(True)
            self.play_last_voice_reply()
        if result.get("audio_status"):
            self.notify(str(result["audio_status"]), "info")
        self.voice_turn_finished.emit(True, str(result.get("tutor_text", "Ответ наставника готов.")))

    def play_last_voice_reply(self):
        if not self._last_audio:
            self.notify("Нет сгенерированного голосового ответа.", "warning")
            return
        if self._playback_worker and self._playback_worker.isRunning():
            self.notify("Предыдущая озвучка ещё воспроизводится.", "warning")
            return
        self._playback_worker = AudioPlaybackWorker(
            self._last_audio, self, volume=getattr(self.ctx.config, "voice_volume", 0.85)
        )
        self.voice_speech_started.emit()
        self._playback_worker.failed.connect(lambda error: self.notify(f"Не удалось воспроизвести аудио: {error}", "error"))
        self._playback_worker.finished_playback.connect(self.voice_speech_finished.emit)
        self._playback_worker.finished_playback.connect(lambda: self.notify("Голосовой ответ завершён.", "success"))
        playback = self._playback_worker
        playback.finished.connect(lambda current=playback: self._release_playback_worker(current))
        playback.start()
        self.notify("Воспроизводится английский голосовой ответ.", "info")

    def _start_english_worker(self, callback, on_success, *, failed_callback=None):
        if self._worker and self._worker.isRunning():
            self.notify("Предыдущая операция ещё выполняется.", "warning")
            return False
        worker = ServiceWorker(callback, self)
        self._worker = worker
        worker.succeeded.connect(on_success)
        worker.failed.connect(failed_callback or self._on_failure)
        worker.finished.connect(lambda current=worker: self._release_service_worker(current))
        worker.start()
        return True

    def start_listening_exercise(self):
        samples = {
            "A1": ("Emma lives in a small town. She goes to school by bus every morning.", "How does Emma go to school?", "By bus"),
            "A2": ("Daniel arrived at the station early because his train was delayed yesterday.", "Why did Daniel arrive early?", "Because his train was delayed"),
            "B1": ("The local library has extended its opening hours to help students prepare for exams.", "Why did the library extend its hours?", "To help students prepare for exams"),
            "B2": ("The research team postponed the launch after identifying an issue during the final safety review.", "Why was the launch postponed?", "Because an issue was found during the safety review"),
            "C1": ("Although the proposal was initially controversial, the committee approved it after reviewing the long-term evidence.", "When did the committee approve the proposal?", "After reviewing the long-term evidence"),
        }
        text, question, expected = samples.get(self._level, samples["A1"])
        self.listening_feedback.setText("Подготавливаю английское аудио и вопрос…")
        self.listening_check_button.setEnabled(False)
        self.listening_play_button.setEnabled(False)
        self._start_english_worker(
            lambda: self.ctx.english.create_listening_exercise(
                text, self._level, [question], [expected]
            ), self._show_listening_exercise,
        )

    def _show_listening_exercise(self, result):
        self._listening_exercise_id = result.get("id")
        audio = result.get("audio")
        self._last_listening_audio = bytes(audio) if isinstance(audio, (bytes, bytearray)) else None
        self.listening_feedback.setText(
            f"{result.get('questions', ['Ответь на вопрос по аудио.'])[0]}\n"
            + ("Аудио готово. Прослушай и введи ответ." if self._last_listening_audio else
               str(result.get("audio_status", "Английский TTS недоступен.")))
        )
        self.listening_play_button.setEnabled(bool(self._last_listening_audio))
        self.listening_check_button.setEnabled(bool(self._listening_exercise_id))

    def play_listening_audio(self):
        if not self._last_listening_audio:
            self.notify("Английское аудио недоступно: проверь установленный English SAPI voice.", "warning")
            return
        if self._playback_worker and self._playback_worker.isRunning():
            self.notify("Предыдущая озвучка ещё воспроизводится.", "warning")
            return
        worker = AudioPlaybackWorker(
            self._last_listening_audio, self, volume=getattr(self.ctx.config, "voice_volume", 0.85)
        )
        self._playback_worker = worker
        self.voice_speech_started.emit()
        worker.failed.connect(lambda error: self.notify(f"Не удалось воспроизвести аудио: {error}", "error"))
        worker.finished_playback.connect(self.voice_speech_finished.emit)
        worker.finished.connect(lambda current=worker: self._release_playback_worker(current))
        worker.start()

    def check_listening_answer(self):
        exercise_id = self._listening_exercise_id
        answer = self.listening_answer.text().strip()
        if not exercise_id or not answer:
            self.notify("Создай аудирование и введи ответ.", "warning")
            return
        self._start_english_worker(
            lambda: self.ctx.english.check_listening_answers(exercise_id, [answer]),
            self._show_listening_result,
        )

    def _show_listening_result(self, result):
        message = result.get("message", "")
        if result.get("status") == "completed":
            message = f"Результат: {result.get('passed', 0)}/{result.get('total', 0)}. " + message
            try:
                transcript = self.ctx.english.reveal_listening_transcript(self._listening_exercise_id)
                message += f"\nТекст для разбора: {transcript}"
            except Exception as exc:
                log.warning("Listening transcript could not be revealed after the attempt: %s", exc)
        self.listening_feedback.setText(message or str(result))

    def assess_pronunciation(self):
        expected = self.pronunciation_target.text().strip()
        if not expected:
            self.notify("Сначала введи фразу на английском для сравнения.", "warning")
            return
        audio_path, _ = QFileDialog.getOpenFileName(
            self, "Выбрать запись для проверки произношения", "", "WAV audio (*.wav)"
        )
        if not audio_path:
            return
        self.pronunciation_feedback.setText("Проверяю английскую транскрипцию…")
        self._start_english_worker(
            lambda: self.ctx.english.assess_pronunciation(audio_path, expected, self._level),
            self._show_pronunciation_result,
        )

    def _show_pronunciation_result(self, result):
        if result.get("status") == "completed":
            self.pronunciation_feedback.setText(
                f"Совпадение распознанного текста: {float(result.get('similarity', 0)) * 100:.1f}%\n"
                f"Распознано: {result.get('transcript', '')}\n{result.get('feedback', '')}"
            )
        else:
            self.pronunciation_feedback.setText(
                str(result.get("message", "Английский STT-провайдер недоступен."))
            )

    def _on_failure(self, error):
        self.voice_turn_finished.emit(False, str(error))
        self.notify(f"Ошибка English Mode: {error}", "error")

    def assess_level(self):
        sample = self.reply_input.toPlainText().strip()
        if not sample:
            sample = self.dialogue.toPlainText()[-1500:]
        if not sample:
            self.notify("Добавь несколько предложений на английском для оценки.", "warning")
            return
        if self._worker and self._worker.isRunning():
            self.notify("Предыдущая операция ещё выполняется.", "warning")
            return
        self._worker = ServiceWorker(lambda: self.ctx.english.assess_level(sample), self)
        self._worker.succeeded.connect(self._show_assessment)
        self._worker.failed.connect(self._on_failure)
        worker = self._worker
        worker.finished.connect(lambda current=worker: self._release_service_worker(current))
        worker.start()

    def _release_service_worker(self, worker):
        if self._worker is worker:
            self._worker = None
        worker.deleteLater()

    def _release_playback_worker(self, worker):
        if self._playback_worker is worker:
            self._playback_worker = None
        worker.deleteLater()

    def _show_assessment(self, result):
        level = result.get("level", "A1")
        self.level_combo.setCurrentText(level)
        self.level_badge.setText(f"CEFR · {level}")
        self.correction_text.setText(f"Предварительный уровень: {level}\nОценка: {result.get('score', 0)}\n{result.get('evidence', '')}")
        self.notify(f"Оценка уровня: {level}", "success")

    def add_word(self):
        raw = self.word_input.toPlainText().strip()
        if "—" not in raw and "-" not in raw:
            self.notify("Используй формат: word — перевод.", "warning")
            return
        separator = "—" if "—" in raw else "-"
        word, translation = [part.strip() for part in raw.split(separator, 1)]
        if not word or not translation:
            self.notify("Нужно указать слово и перевод.", "warning")
            return
        try:
            self.ctx.english.add_vocabulary_word(word, translation, level=self._level)
            self.word_input.clear()
            self._refresh_vocabulary()
            self.notify("Слово добавлено в словарь.", "success")
        except Exception as exc:
            self.notify(f"Не удалось сохранить слово: {exc}", "error")
