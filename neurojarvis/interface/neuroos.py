from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from PyQt5.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from neurojarvis.agent.actions import ActionValidator
from neurojarvis.agent.json_repair import repair_json
from neurojarvis.ai.ollama_client import OllamaClient
from neurojarvis.storage.memory_store import MemoryStore

log = logging.getLogger(__name__)

STYLE = """
QDialog,QWidget{background:#10111a;color:#e5e7f5;font-family:'Segoe UI';}
QFrame#card{background:#191b29;border:1px solid #34364d;border-radius:14px;}
QLabel#muted{color:#969ab5;}
QPushButton{background:#24273b;border:1px solid #41435d;border-radius:9px;padding:8px 12px;}
QPushButton:hover{background:#343957;border-color:#8174bd;}
QPushButton:disabled{color:#77798e;background:#1a1c29;border-color:#303247;}
QPushButton#primary{background:#6239a0;border:1px solid #9671ca;color:#fff;font-weight:600;}
QPushButton#danger{background:#482431;border:1px solid #875267;color:#ffdce5;}
QLineEdit,QTextEdit,QComboBox{background:#171927;border:1px solid #3a3d55;border-radius:8px;padding:8px;selection-background-color:#7040a5;}
QProgressBar{border:1px solid #393d55;border-radius:5px;text-align:center;height:9px;}
QProgressBar::chunk{background:#8c76e8;border-radius:4px;}
QTabWidget::pane{border:1px solid #363b59;border-radius:12px;background:#0c1020;}
QTabBar::tab{background:#191b2b;padding:9px 14px;margin-right:3px;border-radius:7px;color:#aeb1c9;}
QTabBar::tab:selected{background:#3b2a55;color:#fff;border:1px solid #6e4b9e;}
QListWidget{background:#151827;border:1px solid #343950;border-radius:8px;padding:4px;}
QListWidget::item{padding:7px;border-radius:5px;}
QListWidget::item:selected{background:#3b2a55;}
"""


class TelemetryWorker(QThread):
    snapshot = pyqtSignal(dict)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()
        self.requestInterruption()

    def run(self) -> None:
        try:
            import psutil

            psutil.cpu_percent(interval=None)
            while not self._stop.is_set() and not self.isInterruptionRequested():
                net = psutil.net_io_counters()
                values = {
                    "cpu": float(psutil.cpu_percent(interval=0.5)),
                    "ram": float(psutil.virtual_memory().percent),
                    "network": int(net.bytes_sent + net.bytes_recv),
                    "processes": len(psutil.pids()),
                    "gpu": "Нет данных",
                    "vram": "Нет данных",
                    "temperature": "Нет данных",
                }
                self.snapshot.emit(values)
        except Exception as exc:
            log.exception("Neuro Desktop telemetry failed")
            self.snapshot.emit({"error": str(exc)})


class PlanWorker(QThread):
    progress = pyqtSignal(str)
    completed = pyqtSignal(object)
    failed = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, plan: list[dict[str, Any]], parent=None, registry=None) -> None:
        super().__init__(parent)
        self.plan = plan
        self.registry = registry
        self._stop = threading.Event()

    def stop(self) -> None:
        self._stop.set()

    def run(self) -> None:
        records: list[dict[str, Any]] = []
        try:
            registry = self.registry
            if registry is None:
                from neurojarvis.agent.registry import ToolRegistry
                registry = ToolRegistry()
            total = len(self.plan)
            for index, step in enumerate(self.plan, 1):
                if self._stop.is_set():
                    self.cancelled.emit()
                    return
                tool = str(step.get("do", "")).strip().lower()
                self.progress.emit(f"Шаг {index}/{total}: {tool}")
                started = time.time()
                if tool == "wait":
                    seconds = max(0.0, min(25.0, float(step.get("sec", step.get("seconds", 1.5)))))
                    if self._stop.wait(seconds):
                        self.cancelled.emit()
                        return
                    result = {"ok": True, "message": f"Пауза {seconds:g} сек. завершена.", "tool": tool}
                else:
                    result = registry.execute(
                        tool,
                        {key: value for key, value in step.items() if key != "do"},
                        self._stop,
                    )
                record = {
                    "step": index,
                    "tool": tool,
                    "started": started,
                    "finished": time.time(),
                    "result": result,
                }
                records.append(record)
                self.progress.emit(str(result.get("message", tool)))
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                self.completed.emit(records)
        except Exception as exc:
            if self._stop.is_set():
                self.cancelled.emit()
            else:
                log.exception("NeuroFlow execution failed")
                self.failed.emit(str(exc))


class TranslationWorker(QThread):
    result_ready = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, base_url: str, model: str, text: str, target_language: str, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url
        self.model = model
        self.source_text = text
        self.target_language = target_language
        self._stop = threading.Event()
        self._client: OllamaClient | None = None

    def stop(self) -> None:
        self._stop.set()
        if self._client is not None:
            self._client.cancel_active()

    def run(self) -> None:
        try:
            if not self.source_text.strip():
                raise ValueError("Введите текст для перевода.")
            if not self.target_language.strip():
                raise ValueError("Укажите язык перевода.")
            client = OllamaClient(self.base_url)
            self._client = client
            messages = [
                {
                    "role": "system",
                    "content": (
                        f"Переведи текст на язык: {self.target_language}. "
                        "Сохрани смысл, имена, числа, абзацы и разметку. "
                        "Верни только перевод, без вступления и пояснений."
                    ),
                },
                {"role": "user", "content": self.source_text[:12000]},
            ]
            chunks: list[str] = []
            for chunk in client.stream_chat(
                self.model,
                messages,
                num_ctx=4096,
                temperature=0.1,
                keep_alive="5m",
                cancel_event=self._stop,
            ):
                if self._stop.is_set():
                    return
                chunks.append(chunk)
            if self._stop.is_set():
                return
            translated = "".join(chunks).strip()
            if not translated:
                raise RuntimeError("Модель не вернула перевод.")
            self.result_ready.emit(translated)
        except Exception as exc:
            if not self._stop.is_set():
                log.exception("Neuro Desktop translation failed")
                self.failed.emit(str(exc))


class NeuroHUD(QDialog):
    stop_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("NeuroHUD · Task status")
        self.setWindowFlags(self.windowFlags() | Qt.WindowStaysOnTopHint)
        self.setStyleSheet(STYLE)
        self.resize(360, 280)
        layout = QVBoxLayout(self)
        self.task = QLabel("Нет активной задачи")
        self.stage = QLabel("Ожидание")
        self.tool = QLabel("Инструмент: —")
        self.steps = QListWidget()
        self.error = QLabel("")
        self.error.setStyleSheet("color:#ff879d")
        self.error.setWordWrap(True)
        for widget in (self.task, self.stage, self.tool, self.steps, self.error):
            layout.addWidget(widget)
        stop_button = QPushButton("■ Остановить")
        stop_button.setObjectName("danger")
        stop_button.clicked.connect(self.stop_requested.emit)
        layout.addWidget(stop_button)

    def update_task(self, title: str, stage: str, tool: str = "", steps=None, error: str = "") -> None:
        self.task.setText(title)
        self.stage.setText(stage)
        self.tool.setText("Инструмент: " + (tool or "—"))
        self.error.setText(error)
        if steps is not None:
            self.steps.clear()
            self.steps.addItems(steps)


class NeuroOSDialog(QDialog):
    """Telemetry, explicit local memory, validated workflows and Ollama translation."""

    def __init__(self, parent=None, tool_registry=None) -> None:
        super().__init__(parent)
        self.tool_registry = tool_registry
        self.setWindowTitle("NeuroJarvis · Desktop Environment")
        self.setMinimumSize(720, 600)
        self.resize(900, 720)
        self.setStyleSheet(STYLE)
        self._telemetry_labels: dict[str, QLabel] = {}
        self._scenario_buttons: dict[str, QPushButton] = {}
        self._flow_worker: PlanWorker | None = None
        self._translation_worker: TranslationWorker | None = None
        self._closing = False
        self._cinema_active = False
        self._previous_parent_size = None

        root = QVBoxLayout(self)
        tabs = QTabWidget()
        root.addWidget(tabs)
        tabs.addTab(self._telemetry(), "Telemetry")
        tabs.addTab(self._scenarios(), "Quick Actions")
        tabs.addTab(self._memory(), "NeuroMemory")
        tabs.addTab(self._flows(), "NeuroFlow")
        tabs.addTab(self._translator(), "Voice Translator")

        self.worker = TelemetryWorker(self)
        self.worker.snapshot.connect(self._update_telemetry)
        self.worker.start()

        self._mem_path = Path.home() / ".neurojarvis" / "memory.json"
        self.memory_store = MemoryStore(self._mem_path)
        self.memory_enabled.setChecked(self.memory_store.enabled)
        self._load_memory()

        self._flow_file = Path.home() / ".neurojarvis" / "flows.json"
        self._flow_file.parent.mkdir(parents=True, exist_ok=True)
        self._load_flows()

    def _card(self, title: str):
        from PyQt5.QtWidgets import QFrame

        frame = QFrame()
        frame.setObjectName("card")
        layout = QVBoxLayout(frame)
        heading = QLabel(title)
        heading.setStyleSheet("font-weight:600;color:#d9d4f1;")
        layout.addWidget(heading)
        return frame, layout

    def _telemetry(self) -> QWidget:
        widget = QWidget()
        layout = QGridLayout(widget)
        keys = ["cpu", "ram", "gpu", "vram", "network", "processes", "temperature"]
        for index, key in enumerate(keys):
            card, card_layout = self._card(key.upper())
            label = QLabel("Ожидание данных…")
            label.setObjectName("metric_" + key)
            label.setStyleSheet("font-size:18px;font-weight:600;color:#c7b5f2;")
            card_layout.addWidget(label)
            self._telemetry_labels[key] = label
            layout.addWidget(card, index // 2, index % 2)
        note = QLabel("Сбор показателей выполняется в фоновом потоке. GPU и температура отображаются, только если Windows предоставляет поддерживаемые счётчики.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        layout.addWidget(note, 4, 0, 1, 2)
        return widget

    def _update_telemetry(self, values: dict) -> None:
        if "error" in values:
            label = self._telemetry_labels.get("cpu")
            if label is not None:
                label.setToolTip(str(values["error"]))
            return
        for key, value in values.items():
            label = self._telemetry_labels.get(key)
            if label is None:
                continue
            if key in {"cpu", "ram"}:
                label.setText(f"{float(value):.1f}%")
            elif key == "network":
                label.setText(f"{float(value) / (1024 ** 2):.1f} MB")
            else:
                label.setText(str(value))

    def _scenarios(self) -> QWidget:
        widget = QWidget()
        layout = QGridLayout(widget)
        descriptions = {
            "Cinema Mode": "Скрывает боковую панель и разворачивает рабочее окно.",
            "Morning Briefing": "Готовит запрос локальной модели для краткой утренней сводки.",
            "Work Space": "Создаёт новый локальный чат.",
            "Focus Mode": "Переключает режим окна поверх остальных приложений.",
            "Minimize NeuroJarvis": "Сворачивает только окно NeuroJarvis.",
            "Analyze Screen": "Делает снимок экрана через основное окно.",
        }
        for index, (name, description) in enumerate(descriptions.items()):
            card, card_layout = self._card(name)
            label = QLabel(description)
            label.setWordWrap(True)
            label.setStyleSheet("color:#9ba0b9;")
            button = QPushButton("Выполнить")
            button.setObjectName("primary" if name in {"Work Space", "Analyze Screen"} else "")
            button.clicked.connect(lambda _checked=False, action=name: self._scenario(action))
            card_layout.addWidget(label)
            card_layout.addWidget(button)
            self._scenario_buttons[name] = button
            layout.addWidget(card, index // 2, index % 2)
        return widget

    def _scenario(self, name: str) -> None:
        parent = self.parentWidget()
        if parent is None:
            QMessageBox.warning(self, "Neuro Desktop", "Основное окно NeuroJarvis недоступно.")
            return
        if name == "Work Space":
            callback = getattr(parent, "new_chat", None)
            if callable(callback):
                callback()
                parent.raise_()
                parent.activateWindow()
            return
        if name == "Morning Briefing":
            callback = getattr(parent, "_use_quick_prompt", None)
            prompt = (
                "Составь краткую утреннюю сводку на русском языке: текущая дата, важные события, "
                "погода только при наличии актуальных данных, планирование дня и 3 полезных приоритета. "
                "Не выдумывай свежие факты и отмечай, если нет доступа к интернету."
            )
            if callable(callback):
                callback(prompt)
                parent.raise_()
                parent.activateWindow()
            return
        if name == "Focus Mode":
            currently_enabled = bool(parent.windowFlags() & Qt.WindowStaysOnTopHint)
            parent.setWindowFlag(Qt.WindowStaysOnTopHint, not currently_enabled)
            parent.show()
            parent.raise_()
            state = "включён" if not currently_enabled else "выключен"
            self._scenario_buttons[name].setText("Выключить фокус" if not currently_enabled else "Включить фокус")
            self._scenario_buttons[name].setToolTip(f"Режим фокуса {state}")
            return
        if name == "Minimize NeuroJarvis":
            parent.showMinimized()
            return
        if name == "Analyze Screen":
            callback = getattr(parent, "capture_screen", None)
            if callable(callback):
                self.hide()
                QTimer.singleShot(220, callback)
                QTimer.singleShot(700, self.show)
            else:
                QMessageBox.warning(self, "Снимок экрана", "Функция снимка экрана основного окна недоступна.")
            return
        if name == "Cinema Mode":
            sidebar = getattr(parent, "sidebar", None)
            if sidebar is None:
                QMessageBox.warning(self, "Cinema Mode", "Боковая панель основного окна не найдена.")
                return
            self._cinema_active = not self._cinema_active
            sidebar.setVisible(not self._cinema_active)
            if self._cinema_active:
                self._previous_parent_size = parent.size()
                parent.showMaximized()
                self._scenario_buttons[name].setText("Вернуть интерфейс")
            else:
                parent.showNormal()
                if self._previous_parent_size is not None:
                    parent.resize(self._previous_parent_size)
                self._scenario_buttons[name].setText("Включить Cinema Mode")

    def _memory(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        self.memory_enabled = QCheckBox("Локальная память включена (сохранение только по нажатию)")
        layout.addWidget(self.memory_enabled)
        self.memory_list = QListWidget()
        layout.addWidget(self.memory_list, 1)
        self.memory_input = QLineEdit()
        self.memory_input.setPlaceholderText("Факт, который пользователь явно разрешает сохранить")
        layout.addWidget(self.memory_input)
        row = QHBoxLayout()
        add = QPushButton("Сохранить факт")
        edit = QPushButton("Редактировать")
        delete = QPushButton("Удалить")
        add.clicked.connect(self._memory_add)
        edit.clicked.connect(self._memory_edit)
        delete.clicked.connect(self._memory_delete)
        row.addWidget(add)
        row.addWidget(edit)
        row.addWidget(delete)
        layout.addLayout(row)
        self.memory_enabled.toggled.connect(self._memory_toggle)
        return widget

    def _load_memory(self) -> None:
        self.memory_list.clear()
        self._memory_data = list(self.memory_store.items)
        for item in self._memory_data:
            text = f"{item.get('date', '')} · {item.get('source', 'user-approved')} · {item.get('fact', '')}"
            self.memory_list.addItem(text)
        self.memory_input.setEnabled(self.memory_store.enabled)

    def _memory_toggle(self, enabled: bool) -> None:
        try:
            self.memory_store.set_enabled(enabled)
            self.memory_input.setEnabled(enabled)
            self.memory_list.setEnabled(enabled)
        except Exception as exc:
            QMessageBox.warning(self, "NeuroMemory", str(exc))

    def _memory_add(self) -> None:
        fact = self.memory_input.text().strip()
        if not fact:
            return
        try:
            self.memory_store.add(fact, date=time.strftime("%Y-%m-%d"))
        except Exception as exc:
            QMessageBox.warning(self, "NeuroMemory", str(exc))
            return
        self.memory_input.clear()
        self._load_memory()

    def _memory_edit(self) -> None:
        index = self.memory_list.currentRow()
        if index < 0:
            return
        from PyQt5.QtWidgets import QInputDialog

        current = str(self._memory_data[index].get("fact", ""))
        value, accepted = QInputDialog.getText(self, "Редактирование факта", "Факт:", text=current)
        if accepted and value.strip():
            try:
                self.memory_store.update(index, value)
                self._load_memory()
            except Exception as exc:
                QMessageBox.warning(self, "NeuroMemory", str(exc))

    def _memory_delete(self) -> None:
        index = self.memory_list.currentRow()
        if index < 0:
            return
        answer = QMessageBox.question(
            self, "Удаление факта", "Удалить выбранный факт из локальной памяти?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer == QMessageBox.Yes:
            try:
                self.memory_store.delete(index)
                self._load_memory()
            except Exception as exc:
                QMessageBox.warning(self, "NeuroMemory", str(exc))

    def _flows(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        header = QLabel("Создавайте планы в JSON. Каждый шаг сначала проходит тот же валидатор, что и AI-инструменты.")
        header.setWordWrap(True)
        header.setStyleSheet("color:#a7aac0;")
        layout.addWidget(header)
        self.flow_name = QLineEdit()
        self.flow_name.setPlaceholderText("Название сценария")
        layout.addWidget(self.flow_name)
        self.flow_steps = QTextEdit()
        self.flow_steps.setAcceptRichText(False)
        self.flow_steps.setPlaceholderText(
            '{\n  "steps": [\n    {"tool": "open_site", "args": {"name": "YouTube"}},\n'
            '    {"tool": "wait", "args": {"seconds": 2}}\n  ]\n}'
        )
        layout.addWidget(self.flow_steps, 2)
        row = QHBoxLayout()
        self.flow_save_button = QPushButton("Сохранить план")
        self.flow_load_button = QPushButton("Загрузить выбранный")
        self.flow_run_button = QPushButton("▶ Запустить")
        self.flow_run_button.setObjectName("primary")
        self.flow_stop_button = QPushButton("■ Остановить")
        self.flow_stop_button.setObjectName("danger")
        self.flow_stop_button.setEnabled(False)
        self.flow_import_button = QPushButton("Импорт JSON…")
        for button in (self.flow_save_button, self.flow_load_button, self.flow_run_button, self.flow_stop_button, self.flow_import_button):
            row.addWidget(button)
        layout.addLayout(row)
        self.flow_progress = QProgressBar()
        self.flow_progress.setRange(0, 0)
        self.flow_progress.hide()
        layout.addWidget(self.flow_progress)
        self.flow_status = QLabel("План не запущен")
        self.flow_status.setWordWrap(True)
        self.flow_status.setStyleSheet("color:#a7aac0;")
        layout.addWidget(self.flow_status)
        self.flow_history = QListWidget()
        layout.addWidget(self.flow_history, 1)
        self.flow_save_button.clicked.connect(self._flow_save)
        self.flow_load_button.clicked.connect(self._flow_load_selected)
        self.flow_run_button.clicked.connect(self._flow_run)
        self.flow_stop_button.clicked.connect(self._flow_stop)
        self.flow_import_button.clicked.connect(self._flow_import)
        self.flow_history.itemDoubleClicked.connect(lambda _item: self._flow_load_selected())
        return widget

    def _read_flows(self) -> list[dict[str, Any]]:
        try:
            data = json.loads(self._flow_file.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [item for item in data if isinstance(item, dict)]
        except (OSError, ValueError, TypeError):
            pass
        return []

    def _load_flows(self) -> None:
        self.flow_history.clear()
        for item in self._read_flows():
            name = str(item.get("name", "Без названия"))[:80]
            saved = str(item.get("saved_at", ""))
            row = QListWidgetItem(f"{saved} · {name}")
            row.setData(Qt.UserRole, item.get("id"))
            self.flow_history.addItem(row)

    def _write_flows(self, items: list[dict[str, Any]]) -> None:
        self._flow_file.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary_name = tempfile.mkstemp(prefix="flows-", suffix=".tmp", dir=self._flow_file.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                json.dump(items, file, ensure_ascii=False, indent=2)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary_name, self._flow_file)
        finally:
            if os.path.exists(temporary_name):
                os.unlink(temporary_name)

    @staticmethod
    def _validate_flow_text(text: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        parsed = repair_json(text)
        normalized = ActionValidator().normalize(parsed)
        raw_steps = parsed.get("steps") if isinstance(parsed, dict) else parsed
        if not isinstance(raw_steps, list):
            raise ValueError("План должен содержать массив steps.")
        return raw_steps, normalized

    def _flow_save(self) -> None:
        name = self.flow_name.text().strip() or "Новый сценарий"
        try:
            raw_steps, normalized = self._validate_flow_text(self.flow_steps.toPlainText())
        except Exception as exc:
            QMessageBox.warning(self, "Проверка плана", f"Сценарий не сохранён:\n{exc}")
            return
        items = self._read_flows()
        record = {
            "id": uuid.uuid4().hex,
            "name": name[:80],
            "steps": normalized,
            "saved_at": time.strftime("%Y-%m-%d %H:%M"),
        }
        items.append(record)
        try:
            self._write_flows(items)
        except OSError as exc:
            QMessageBox.warning(self, "NeuroFlow", f"Не удалось сохранить файл сценариев:\n{exc}")
            return
        self._load_flows()
        self.flow_status.setText(f"Сохранён сценарий «{name}»: {len(raw_steps)} шаг(ов).")

    def _flow_load_selected(self) -> None:
        selected = self.flow_history.currentItem()
        if selected is None:
            return
        flow_id = selected.data(Qt.UserRole)
        record = next((item for item in self._read_flows() if item.get("id") == flow_id), None)
        if not record:
            self.flow_status.setText("Сохранённый сценарий не найден.")
            return
        self.flow_name.setText(str(record.get("name", "")))
        self.flow_steps.setPlainText(json.dumps({"steps": record.get("steps", [])}, ensure_ascii=False, indent=2))
        self.flow_status.setText(f"Загружен сценарий «{record.get('name', '')}».")

    def _flow_import(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Импорт плана NeuroFlow", str(Path.home()), "JSON (*.json);;Все файлы (*.*)")
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8")
            self._validate_flow_text(text)
        except Exception as exc:
            QMessageBox.warning(self, "Импорт плана", f"Файл не прошёл проверку:\n{exc}")
            return
        self.flow_steps.setPlainText(text)
        if not self.flow_name.text().strip():
            self.flow_name.setText(Path(path).stem)
        self.flow_status.setText("План импортирован и прошёл проверку.")

    def _flow_run(self) -> None:
        if self._flow_worker and self._flow_worker.isRunning():
            return
        try:
            _raw_steps, normalized = self._validate_flow_text(self.flow_steps.toPlainText())
        except Exception as exc:
            QMessageBox.warning(self, "NeuroFlow", f"Сначала исправьте план:\n{exc}")
            return
        names = [str(step.get("do", "")) for step in normalized]
        preview = "\n".join(f"{index}. {name}" for index, name in enumerate(names, 1))
        answer = QMessageBox.question(
            self,
            "Запуск NeuroFlow",
            "Запустить проверенный план?\n\n" + preview + "\n\nОпасные системные операции без отдельного подтверждения будут отклонены.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        worker = PlanWorker(normalized, self, registry=self.tool_registry)
        self._flow_worker = worker
        worker.progress.connect(self.flow_status.setText)
        worker.completed.connect(self._flow_completed)
        worker.failed.connect(self._flow_failed)
        worker.cancelled.connect(lambda: self.flow_status.setText("Сценарий остановлен."))
        worker.finished.connect(lambda source=worker: self._flow_finished(source))
        self.flow_run_button.setEnabled(False)
        self.flow_stop_button.setEnabled(True)
        self.flow_progress.show()
        self.flow_status.setText("Запускаю сценарий в фоновом потоке…")
        worker.start()

    def _flow_completed(self, records: list[dict[str, Any]]) -> None:
        successes = sum(1 for item in records if item.get("result", {}).get("ok"))
        self.flow_status.setText(f"Сценарий завершён: успешно {successes} из {len(records)} шагов.")

    def _flow_failed(self, message: str) -> None:
        self.flow_status.setText("Ошибка сценария: " + str(message)[:500])

    def _flow_stop(self) -> None:
        if self._flow_worker and self._flow_worker.isRunning():
            self._flow_worker.stop()
            self.flow_stop_button.setEnabled(False)
            self.flow_status.setText("Запрошена отмена. Текущий системный/браузерный вызов завершится на безопасной границе.")

    def _flow_finished(self, worker: PlanWorker) -> None:
        if self._flow_worker is worker:
            self._flow_worker = None
        self.flow_run_button.setEnabled(True)
        self.flow_stop_button.setEnabled(False)
        self.flow_progress.hide()

    def _translator(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        intro = QLabel("Перевод выполняется выбранной локальной моделью Ollama. Текст не отправляется стороннему сервису.")
        intro.setWordWrap(True)
        intro.setStyleSheet("color:#a7aac0;")
        layout.addWidget(intro)
        form = QFormLayout()
        self.target_language = QComboBox()
        self.target_language.setEditable(True)
        self.target_language.addItems(["Английский", "Русский", "Немецкий", "Французский", "Испанский", "Китайский"])
        form.addRow("Язык результата", self.target_language)
        layout.addLayout(form)
        self.transcript = QTextEdit()
        self.transcript.setPlaceholderText("Вставьте текст для перевода…")
        self.translation = QTextEdit()
        self.translation.setPlaceholderText("Здесь появится перевод")
        layout.addWidget(QLabel("Исходный текст"))
        layout.addWidget(self.transcript, 1)
        layout.addWidget(QLabel("Перевод"))
        layout.addWidget(self.translation, 1)
        row = QHBoxLayout()
        self.translate_button = QPushButton("Перевести локально")
        self.translate_button.setObjectName("primary")
        self.translate_stop_button = QPushButton("Остановить")
        self.translate_stop_button.setObjectName("danger")
        self.translate_stop_button.setEnabled(False)
        copy = QPushButton("Копировать результат")
        self.translate_button.clicked.connect(self._translate)
        self.translate_stop_button.clicked.connect(self._translate_stop)
        copy.clicked.connect(lambda: QApplication.clipboard().setText(self.translation.toPlainText()))
        row.addWidget(self.translate_button)
        row.addWidget(self.translate_stop_button)
        row.addWidget(copy)
        layout.addLayout(row)
        self.translation_status = QLabel("Готов к переводу")
        self.translation_status.setStyleSheet("color:#a7aac0;")
        layout.addWidget(self.translation_status)
        return widget

    def _translate(self) -> None:
        if self._translation_worker and self._translation_worker.isRunning():
            return
        app_config = getattr(self.parentWidget(), "config", None)
        if app_config is None:
            QMessageBox.warning(self, "Voice Translator", "Не удалось получить настройки локальной модели.")
            return
        source = self.transcript.toPlainText().strip()
        if not source:
            QMessageBox.information(self, "Voice Translator", "Введите текст для перевода.")
            return
        worker = TranslationWorker(
            app_config.ollama_url,
            app_config.model,
            source,
            self.target_language.currentText().strip(),
            self,
        )
        self._translation_worker = worker
        worker.result_ready.connect(self.translation.setPlainText)
        worker.result_ready.connect(lambda _text: self.translation_status.setText("Перевод завершён."))
        worker.failed.connect(lambda message: self.translation_status.setText("Ошибка: " + str(message)[:400]))
        worker.finished.connect(lambda source_worker=worker: self._translation_finished(source_worker))
        self.translate_button.setEnabled(False)
        self.translate_stop_button.setEnabled(True)
        self.translation_status.setText("Модель переводит текст…")
        worker.start()

    def _translate_stop(self) -> None:
        if self._translation_worker and self._translation_worker.isRunning():
            self._translation_worker.stop()
            self.translate_stop_button.setEnabled(False)
            self.translation_status.setText("Отправлен запрос на остановку перевода…")

    def _translation_finished(self, worker: TranslationWorker) -> None:
        if self._translation_worker is worker:
            self._translation_worker = None
        self.translate_button.setEnabled(True)
        self.translate_stop_button.setEnabled(False)

    def _finish_close(self) -> None:
        self._closing = False
        self.close()

    def closeEvent(self, event) -> None:
        if self._closing:
            event.ignore()
            return
        workers = [self.worker, self._flow_worker, self._translation_worker]
        active = [worker for worker in workers if worker is not None and worker.isRunning()]
        if active:
            self._closing = True
            for worker in active:
                stopper = getattr(worker, "stop", None)
                if callable(stopper):
                    stopper()
                worker.finished.connect(self._schedule_close_retry)
            event.ignore()
            QTimer.singleShot(150, self._check_close_workers)
            return
        event.accept()

    def _schedule_close_retry(self) -> None:
        QTimer.singleShot(100, self._check_close_workers)

    def _check_close_workers(self) -> None:
        workers = [self.worker, self._flow_worker, self._translation_worker]
        if any(worker is not None and worker.isRunning() for worker in workers):
            QTimer.singleShot(150, self._check_close_workers)
            return
        self._closing = False
        self.close()
