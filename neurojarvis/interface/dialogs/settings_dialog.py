from __future__ import annotations

import logging
import threading
from dataclasses import replace
from pathlib import Path

from PyQt5.QtCore import QTimer, pyqtSignal, Qt
from PyQt5.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QDoubleSpinBox, QSpinBox, QSlider, QVBoxLayout,
    QScrollArea, QWidget, QApplication,
)
from PyQt5.QtCore import QThread

from ...ai.ollama_client import OllamaClient, OllamaError
from ...ai.workers import ConnectionWorker
from ...config import AppConfig
from ...system.performance import detect_hardware, resolve_performance_policy

log = logging.getLogger(__name__)


class ModelInspectWorker(QThread):
    inspected = pyqtSignal(str, str)

    def __init__(self, base_url: str, model: str, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url
        self.model = model

    def run(self) -> None:
        try:
            capability = OllamaClient(self.base_url).inspect_vision(self.model)
            self.inspected.emit(capability.status, capability.details)
        except (OllamaError, ValueError) as exc:
            self.inspected.emit("error", str(exc))


class VisionTestWorker(QThread):
    result_ready = pyqtSignal(bool, str)

    def __init__(self, base_url: str, model: str, image_path: str, num_ctx: int, parent=None) -> None:
        super().__init__(parent)
        self.base_url = base_url
        self.model = model
        self.image_path = image_path
        self.num_ctx = num_ctx
        self._cancel = threading.Event()
        self._client: OllamaClient | None = None

    def stop(self) -> None:
        self._cancel.set()
        if self._client is not None:
            self._client.cancel_active()

    def run(self) -> None:
        try:
            if self._cancel.is_set():
                return
            image = Path(self.image_path)
            if not image.is_file():
                raise ValueError("Файл изображения не найден.")
            if image.stat().st_size > 15 * 1024 * 1024:
                raise ValueError("Для проверочного запроса выберите изображение размером не более 15 MB.")
            client = OllamaClient(self.base_url)
            self._client = client
            if self._cancel.is_set():
                return
            messages = OllamaClient.build_messages(
                [{"role": "user", "content": "Опиши изображение в двух-трёх предложениях. Если изображение недоступно, прямо сообщи об этом.", "image_path": str(image)}]
            )
            response_text = "".join(
                client.stream_chat(
                    self.model, messages, num_ctx=self.num_ctx, temperature=0.1,
                    keep_alive="5m", cancel_event=self._cancel,
                )
            ).strip()
            if self._cancel.is_set():
                return
            if response_text:
                self.result_ready.emit(
                    True, "Ollama приняла запрос с изображением и вернула текст. Это подтверждает работу транспортного пути, "
                    "но правильность визуального понимания нужно проверить по ответу модели:\n\n"
                    + response_text[:1800]
                )
            else:
                self.result_ready.emit(False, "Модель не вернула текстовый ответ. Поддержка Vision не подтверждена.")
        except Exception as exc:
            if self._cancel.is_set():
                return
            log.exception("Vision image test failed")
            self.result_ready.emit(False, f"Практический тест Vision не пройден: {exc}")


class SettingsDialog(QDialog):
    settings_saved = pyqtSignal(object)

    def __init__(self, config: AppConfig, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Настройки NeuroJarvis")
        self.setMinimumSize(680, 620)
        self.resize(760, 760)
        self._config = config
        self._connection_worker: ConnectionWorker | None = None
        self._inspect_worker: ModelInspectWorker | None = None
        self._vision_test_worker: VisionTestWorker | None = None
        self._pending_reject = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        content = QWidget(scroll)
        root = QVBoxLayout(content)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(12)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        title = QLabel("Настройки локального AI")
        title.setObjectName("SectionTitle")
        root.addWidget(title)
        subtitle = QLabel("NeuroJarvis использует локальный сервер Ollama. Настройки применяются после сохранения.")
        subtitle.setObjectName("Muted")
        subtitle.setWordWrap(True)
        root.addWidget(subtitle)

        form = QFormLayout()
        self.url_edit = QLineEdit(config.ollama_url)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.addItem(config.model)
        self.model_combo.setCurrentText(config.model)
        self.context_combo = QComboBox()
        for value in (4096, 8192, 12288, 16384):
            self.context_combo.addItem(f"{value:,}".replace(",", " "), value)
        index = self.context_combo.findData(config.num_ctx)
        self.context_combo.setCurrentIndex(max(0, index))
        self.temperature = QDoubleSpinBox()
        self.temperature.setRange(0.0, 2.0)
        self.temperature.setSingleStep(0.1)
        self.temperature.setValue(config.temperature)
        self.keep_alive = QLineEdit(config.keep_alive)
        form.addRow("Адрес Ollama", self.url_edit)
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_combo, 1)
        self.refresh_button = QPushButton("Обновить список")
        self.refresh_button.clicked.connect(self.refresh_models)
        model_row.addWidget(self.refresh_button)
        form.addRow("Модель", model_row)
        form.addRow("Контекст (num_ctx)", self.context_combo)
        form.addRow("Temperature", self.temperature)
        form.addRow("Время удержания модели", self.keep_alive)
        root.addLayout(form)

        performance_title = QLabel("Адаптивная производительность")
        performance_title.setObjectName("SectionTitle")
        root.addWidget(performance_title)
        self.performance_combo = QComboBox()
        self.performance_combo.addItem("Автоматически", "auto")
        self.performance_combo.addItem("LOW · экономный", "low")
        self.performance_combo.addItem("BALANCED · сбалансированный", "balanced")
        self.performance_combo.addItem("HIGH PERFORMANCE · высокий", "high_performance")
        perf_index = self.performance_combo.findData(config.performance_profile)
        self.performance_combo.setCurrentIndex(max(0, perf_index))
        root.addWidget(self.performance_combo)
        app = QApplication.instance()
        screen_obj = app.primaryScreen() if app is not None else None
        screen_size = None
        if screen_obj is not None:
            screen_geometry = screen_obj.size()
            screen_size = (screen_geometry.width(), screen_geometry.height())
        hardware = detect_hardware(screen_size)
        _snapshot, effective_policy = resolve_performance_policy(config.performance_profile, hardware)
        screen = (f" · экран {hardware.screen_width}×{hardware.screen_height}" if hardware.screen_width else "")
        cpu_ram = f"CPU: {hardware.logical_cpu_count} потоков · RAM: {hardware.total_memory_gb:.1f} GB{screen}"
        gpu_note = (
            "Аппаратные провайдеры: " + ", ".join(hardware.gpu_providers)
            if hardware.gpu_providers else "GPU runtime provider не обнаружен; CPU fallback сохраняется"
        )
        self.performance_info = QLabel(
            f"Обнаружено: {cpu_ram}\nТекущий профиль: {effective_policy.profile.value.upper()}\n{gpu_note}\n"
            "Автоопределение использует CPU/RAM. Выбор GPU для Ollama делает сам backend."
        )
        self.performance_info.setWordWrap(True)
        self.performance_info.setObjectName("Muted")
        root.addWidget(self.performance_info)
        self.performance_combo.currentIndexChanged.connect(self._update_performance_info)
        self._hardware_snapshot = hardware

        self.connection_status = QLabel("Статус сервера не проверен")
        self.connection_status.setObjectName("Muted")
        root.addWidget(self.connection_status)
        row = QHBoxLayout()
        self.test_button = QPushButton("Проверить Ollama")
        self.test_button.clicked.connect(self.test_connection)
        self.inspect_button = QPushButton("Проверить Vision-метаданные")
        self.inspect_button.clicked.connect(self.inspect_model)
        self.image_test_button = QPushButton("Тест с изображением…")
        self.image_test_button.clicked.connect(self.test_vision_with_image)
        row.addWidget(self.test_button)
        row.addWidget(self.inspect_button)
        row.addWidget(self.image_test_button)
        root.addLayout(row)
        self.vision_status = QLabel("Поддержка изображений определяется по API и практическому тесту.")
        self.vision_status.setWordWrap(True)
        self.vision_status.setMaximumHeight(150)
        self.vision_status.setObjectName("Muted")
        self.vision_status.setToolTip("Практический запрос проверяет, как выбранная модель отвечает на прикреплённое изображение.")
        root.addWidget(self.vision_status)

        voice_title = QLabel("Голосовые возможности (локально)")
        voice_title.setObjectName("SectionTitle")
        root.addWidget(voice_title)
        voice_form = QFormLayout()
        voice_row = QHBoxLayout()
        self.voice_path = QLineEdit(config.voice_model_path)
        browse = QPushButton("Выбрать")
        browse.clicked.connect(self.browse_voice_model)
        voice_row.addWidget(self.voice_path, 1)
        voice_row.addWidget(browse)
        voice_form.addRow("Папка модели Vosk", voice_row)
        self.english_voice_path = QLineEdit(config.english_voice_model_path)
        english_browse = QPushButton("Выбрать")
        english_browse.clicked.connect(self.browse_english_voice_model)
        english_voice_row = QHBoxLayout()
        english_voice_row.addWidget(self.english_voice_path, 1)
        english_voice_row.addWidget(english_browse)
        voice_form.addRow("English Vosk model", english_voice_row)
        self.voice_output = QCheckBox("Озвучивать ответы локальным TTS")
        self.voice_output.setChecked(config.voice_output_enabled)
        voice_form.addRow("Голосовой вывод", self.voice_output)
        self.voice_volume = QSlider(Qt.Horizontal)
        self.voice_volume.setRange(0, 100)
        self.voice_volume.setValue(round(config.voice_volume * 100))
        self.voice_volume.setToolTip("Громкость локального голосового ответа")
        voice_form.addRow("Громкость голоса", self.voice_volume)
        self.pause_video_for_voice = QCheckBox("Ставить видео на паузу в управляемом браузере при голосовом вопросе")
        self.pause_video_for_voice.setChecked(config.pause_browser_video_for_voice_questions)
        self.pause_video_for_voice.setToolTip("Работает только с видео в активной Playwright-сессии NeuroJarvis. Не управляет произвольными плеерами.")
        voice_form.addRow("Видео для обучения", self.pause_video_for_voice)

        self.microphone_combo = QComboBox()
        self.microphone_combo.addItem("Системный микрофон по умолчанию", -1)
        try:
            import sounddevice as sd
            for device_index, device in enumerate(sd.query_devices()):
                if int(device.get("max_input_channels", 0)) > 0:
                    self.microphone_combo.addItem(f"{device_index}: {device.get('name', 'Микрофон')}", device_index)
        except Exception as exc:
            log.info("Microphone enumeration unavailable in settings: %s", exc)
        if config.voice_input_device >= 0 and self.microphone_combo.findData(config.voice_input_device) < 0:
            self.microphone_combo.addItem(f"Сохранённое устройство {config.voice_input_device}", config.voice_input_device)
        selected_device = self.microphone_combo.findData(config.voice_input_device)
        self.microphone_combo.setCurrentIndex(max(0, selected_device))
        voice_form.addRow("Устройство микрофона", self.microphone_combo)

        self.voice_speaker_combo = QComboBox()
        self.voice_speaker_combo.addItem("Аидар · нейтральный мужской", "aidar")
        self.voice_speaker_combo.addItem("Евгений · низкий тембр", "eugene")
        speaker_index = self.voice_speaker_combo.findData(config.voice_speaker)
        self.voice_speaker_combo.setCurrentIndex(max(0, speaker_index))
        voice_form.addRow("Голос Silero", self.voice_speaker_combo)
        root.addLayout(voice_form)

        camera_title = QLabel("Камера и DroidCam")
        camera_title.setObjectName("SectionTitle")
        root.addWidget(camera_title)
        camera_form = QFormLayout()
        self.camera_index_spin = QSpinBox()
        self.camera_index_spin.setRange(0, 32)
        self.camera_index_spin.setValue(config.camera_index)
        camera_form.addRow("Индекс локальной камеры", self.camera_index_spin)
        self.camera_url_edit = QLineEdit(config.camera_url)
        self.camera_url_edit.setPlaceholderText("Необязательно: http://адрес-телефона:порт/video")
        self.camera_url_edit.setToolTip("Используется только при запуске камеры. Укажите HTTP/HTTPS URL видеопотока в локальной сети.")
        camera_form.addRow("URL DroidCam / IP-потока", self.camera_url_edit)
        root.addLayout(camera_form)

        browser_title = QLabel("Браузер и профиль")
        browser_title.setObjectName("SectionTitle")
        root.addWidget(browser_title)
        browser_form = QFormLayout()
        profile_row = QHBoxLayout()
        self.browser_profile = QLineEdit(config.browser_profile_dir)
        self.browser_profile.setPlaceholderText("Пусто — использовать профиль NeuroJarvis по умолчанию")
        profile_browse = QPushButton("Выбрать папку")
        profile_browse.clicked.connect(self.browse_browser_profile)
        profile_row.addWidget(self.browser_profile, 1)
        profile_row.addWidget(profile_browse)
        browser_form.addRow("Папка профиля Chromium", profile_row)

        executable_row = QHBoxLayout()
        self.browser_executable = QLineEdit(config.browser_executable_path)
        self.browser_executable.setPlaceholderText("Пусто — автоматический поиск Chrome")
        executable_browse = QPushButton("Выбрать .exe")
        executable_browse.clicked.connect(self.browse_browser_executable)
        executable_row.addWidget(self.browser_executable, 1)
        executable_row.addWidget(executable_browse)
        browser_form.addRow("Исполняемый файл браузера", executable_row)
        root.addLayout(browser_form)

        actions = QHBoxLayout()
        actions.addStretch(1)
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(self.reject)
        save = QPushButton("Сохранить настройки")
        save.setObjectName("Primary")
        save.clicked.connect(self.save_settings)
        actions.addWidget(cancel)
        actions.addWidget(save)
        root.addLayout(actions)

    def _update_performance_info(self, _index: int) -> None:
        requested = str(self.performance_combo.currentData() or "auto")
        _snapshot, policy = resolve_performance_policy(requested, self._hardware_snapshot)
        self.performance_info.setText(
            f"Текущий профиль: {policy.profile.value.upper()}\n{policy.explanation}\n"
            f"Камера: {policy.camera_width}×{policy.camera_height} @ {policy.camera_fps} FPS · "
            f"анимация: {policy.orb_fps} FPS · фоновые потоки: {policy.max_background_threads}"
        )

    def _client_url(self) -> str:
        return self.url_edit.text().strip()

    def test_connection(self) -> None:
        if self._connection_worker and self._connection_worker.isRunning():
            return
        self.test_button.setEnabled(False)
        self.connection_status.setText("Подключение к локальному серверу…")
        self._connection_worker = ConnectionWorker(self._client_url(), self)
        worker = self._connection_worker
        worker.result_ready.connect(self._connection_result)
        worker.finished.connect(lambda w=worker: self._connection_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _connection_finished(self, worker: ConnectionWorker) -> None:
        if self._connection_worker is worker:
            self._connection_worker = None
        self.test_button.setEnabled(True)

    def _connection_result(self, online: bool, message: str, models: list) -> None:
        self.connection_status.setText(("● " if online else "○ ") + message)
        if online and models:
            current = self.model_combo.currentText().strip()
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current:
                self.model_combo.setCurrentText(current)

    def refresh_models(self) -> None:
        self.test_connection()

    def inspect_model(self) -> None:
        if self._inspect_worker and self._inspect_worker.isRunning():
            return
        model = self.model_combo.currentText().strip()
        if not model:
            self.vision_status.setText("Укажите имя модели.")
            return
        self.inspect_button.setEnabled(False)
        self.vision_status.setText("Чтение метаданных модели через Ollama API…")
        self._inspect_worker = ModelInspectWorker(self._client_url(), model, self)
        worker = self._inspect_worker
        worker.inspected.connect(self._vision_result)
        worker.finished.connect(lambda w=worker: self._inspect_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _inspect_finished(self, worker: ModelInspectWorker) -> None:
        if self._inspect_worker is worker:
            self._inspect_worker = None
        self.inspect_button.setEnabled(True)

    def _vision_result(self, status: str, details: str) -> None:
        labels = {"confirmed": "Vision заявлен API", "candidate": "Найден признак Vision", "unknown": "Не подтверждено", "error": "Ошибка проверки"}
        self.vision_status.setText(f"{labels.get(status, status)}: {details}")

    def test_vision_with_image(self) -> None:
        if self._vision_test_worker and self._vision_test_worker.isRunning():
            return
        image_path, _ = QFileDialog.getOpenFileName(
            self, "Выберите изображение для теста Vision", str(Path.home()),
            "Изображения (*.png *.jpg *.jpeg *.webp *.bmp)"
        )
        if not image_path:
            return
        model = self.model_combo.currentText().strip()
        if not model:
            self.vision_status.setText("Сначала укажите имя локальной модели.")
            return
        self.image_test_button.setEnabled(False)
        self.vision_status.setText("Выполняется реальный запрос к выбранной модели с изображением…")
        worker = VisionTestWorker(self._client_url(), model, image_path, int(self.context_combo.currentData()), self)
        self._vision_test_worker = worker
        worker.result_ready.connect(self._vision_test_result)
        worker.finished.connect(lambda w=worker: self._vision_test_finished(w))
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def _vision_test_result(self, success: bool, details: str) -> None:
        self.vision_status.setText(("✓ " if success else "✕ ") + details)

    def _vision_test_finished(self, worker: VisionTestWorker) -> None:
        if self._vision_test_worker is worker:
            self._vision_test_worker = None
        self.image_test_button.setEnabled(True)

    def browse_voice_model(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Папка локальной модели Vosk", self.voice_path.text() or str(Path.home()))
        if path:
            self.voice_path.setText(path)

    def browse_english_voice_model(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Папка английской модели Vosk", self.english_voice_path.text() or str(Path.home())
        )
        if path:
            self.english_voice_path.setText(path)

    def browse_browser_profile(self) -> None:
        path = QFileDialog.getExistingDirectory(
            self, "Папка профиля браузера", self.browser_profile.text() or str(Path.home())
        )
        if path:
            self.browser_profile.setText(path)

    def browse_browser_executable(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Исполняемый файл браузера", self.browser_executable.text() or str(Path.home()),
            "Приложения (*.exe)"
        )
        if path:
            self.browser_executable.setText(path)

    def _active_workers(self) -> list[QThread]:
        return [worker for worker in (self._connection_worker, self._inspect_worker, self._vision_test_worker)
                if worker and worker.isRunning()]

    def accept(self) -> None:
        active = self._active_workers()
        if active:
            QMessageBox.information(
                self, "Проверка ещё выполняется",
                "Сохранение настроек доступно после завершения фоновой проверки: "
                + ", ".join(type(worker).__name__ for worker in active),
            )
            return
        super().accept()

    def reject(self) -> None:
        active = self._active_workers()
        if active:
            self._pending_reject = True
            self.setEnabled(False)
            for worker in active:
                stop = getattr(worker, "stop", None)
                if callable(stop):
                    stop()
                worker.finished.connect(self._finish_pending_reject)
            QTimer.singleShot(150, self._finish_pending_reject)
            return
        super().reject()

    def _finish_pending_reject(self) -> None:
        if not self._pending_reject:
            return
        if not self._active_workers():
            self._pending_reject = False
            super().reject()
        else:
            QTimer.singleShot(250, self._finish_pending_reject)

    def save_settings(self) -> None:
        active = self._active_workers()
        if active:
            QMessageBox.information(
                self, "Проверка ещё выполняется",
                "Дождитесь завершения фоновой проверки перед сохранением настроек: "
                + ", ".join(type(worker).__name__ for worker in active),
            )
            return
        url = self._client_url()
        model = self.model_combo.currentText().strip()
        if not url or not model:
            QMessageBox.warning(self, "Проверьте настройки", "Укажите адрес Ollama и имя модели.")
            return
        executable_path = self.browser_executable.text().strip()
        if executable_path and not Path(executable_path).expanduser().is_file():
            QMessageBox.warning(self, "Путь к браузеру", "Указанный файл браузера не найден.")
            return
        profile_path = self.browser_profile.text().strip()
        camera_url = self.camera_url_edit.text().strip()
        if camera_url:
            from urllib.parse import urlparse
            parsed_camera_url = urlparse(camera_url)
            try:
                _ = parsed_camera_url.port
            except ValueError:
                QMessageBox.warning(self, "URL камеры", "Указан некорректный порт камеры.")
                return
            if (
                parsed_camera_url.scheme.lower() not in {"http", "https"}
                or not parsed_camera_url.hostname
                or any(char.isspace() for char in parsed_camera_url.netloc)
                or parsed_camera_url.username is not None
                or parsed_camera_url.password is not None
            ):
                QMessageBox.warning(self, "URL камеры", "Введите корректный HTTP/HTTPS URL видеопотока без логина и пароля.")
                return
        if profile_path:
            try:
                Path(profile_path).expanduser().mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                QMessageBox.warning(self, "Папка профиля", f"Не удалось создать папку профиля: {exc}")
                return
        config = replace(
            self._config,
            ollama_url=url,
            model=model,
            num_ctx=int(self.context_combo.currentData()),
            temperature=float(self.temperature.value()),
            keep_alive=self.keep_alive.text().strip() or "5m",
            voice_model_path=self.voice_path.text().strip(),
            english_voice_model_path=self.english_voice_path.text().strip(),
            voice_output_enabled=self.voice_output.isChecked(),
            voice_volume=self.voice_volume.value() / 100.0,
            pause_browser_video_for_voice_questions=self.pause_video_for_voice.isChecked(),
            voice_input_device=int(self.microphone_combo.currentData()),
            voice_speaker=str(self.voice_speaker_combo.currentData()),
            browser_profile_dir=profile_path,
            browser_executable_path=executable_path,
            camera_index=int(self.camera_index_spin.value()),
            camera_url=camera_url,
            performance_profile=str(self.performance_combo.currentData() or "auto"),
        )
        self.settings_saved.emit(config)
        self.accept()

    def closeEvent(self, event) -> None:
        if self._active_workers():
            event.ignore()
            self.reject()
            return
        super().closeEvent(event)
