from __future__ import annotations

import logging

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMessageBox, QPushButton, QProgressBar, QTabWidget, QVBoxLayout, QWidget,
)

from ...computer_control.controller import ComputerControlError, SafeComputerController
from ...system.monitor import SystemMonitor
from ...system.worker import MonitorWorker
from ...vision.camera_worker import CameraWorker

log = logging.getLogger(__name__)


class ToolsDialog(QDialog):
    closed_ready = pyqtSignal()
    camera_status_changed = pyqtSignal(str)

    def __init__(self, camera_index: int = 0, parent=None, camera_url: str = "", *,
                 camera_fps: int = 15, camera_width: int = 640, camera_height: int = 480,
                 monitor_interval: float = 2.5) -> None:
        super().__init__(parent)
        self.setWindowTitle("Системные инструменты NeuroJarvis")
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.resize(760, 580)
        self.monitor_worker = MonitorWorker(max(1.0, min(10.0, float(monitor_interval))), self)
        self._close_pending = False
        self._close_retry_scheduled = False
        self.monitor_worker.snapshot_ready.connect(self.update_metrics)
        self.monitor_worker.finished.connect(self._maybe_finish_close)
        self.monitor_worker.start()
        self.controller = SafeComputerController()
        self.camera_index = camera_index
        self.camera_url = str(camera_url or "").strip()
        self.camera_fps = max(5, min(30, int(camera_fps)))
        self.camera_width = max(320, min(1280, int(camera_width)))
        self.camera_height = max(240, min(720, int(camera_height)))
        self.camera_worker: CameraWorker | None = None

        root = QVBoxLayout(self)
        self.tabs = QTabWidget()
        root.addWidget(self.tabs)
        self.tabs.addTab(self._build_system_tab(), "Мониторинг")
        self.tabs.addTab(self._build_camera_tab(), "Камера и жесты")
        self.tabs.addTab(self._build_control_tab(), "Windows Control")

    def _metric_row(self, title: str) -> tuple[QWidget, QProgressBar, QLabel]:
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 6, 0, 6)
        top = QHBoxLayout()
        name = QLabel(title)
        value = QLabel("—")
        value.setObjectName("Muted")
        top.addWidget(name)
        top.addStretch(1)
        top.addWidget(value)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setTextVisible(False)
        layout.addLayout(top)
        layout.addWidget(bar)
        return row, bar, value

    def _build_system_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        intro = QLabel("Показатели обновляются автоматически. GPU* — максимальное значение среди доступных счётчиков отдельных GPU-engine, не суммарная загрузка адаптера. При отсутствии счётчиков значение скрывается.")
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.cpu_row, self.cpu_bar, self.cpu_value = self._metric_row("CPU")
        self.ram_row, self.ram_bar, self.ram_value = self._metric_row("RAM")
        self.gpu_row, self.gpu_bar, self.gpu_value = self._metric_row("GPU engine* (proxy)")
        layout.addWidget(self.cpu_row)
        layout.addWidget(self.ram_row)
        layout.addWidget(self.gpu_row)
        self.system_details = QLabel("Оборудование будет определено автоматически.")
        self.system_details.setObjectName("Muted")
        self.system_details.setWordWrap(True)
        layout.addWidget(self.system_details)
        layout.addStretch(1)
        return page

    def update_metrics(self, data) -> None:
        try:
            self.cpu_bar.setValue(round(data.cpu_percent))
            self.cpu_value.setText(f"{data.cpu_percent:.0f}%")
            self.ram_bar.setValue(round(data.ram_percent))
            self.ram_value.setText(f"{data.ram_used_gb:.1f} / {data.ram_total_gb:.1f} GB · {data.ram_percent:.0f}%")
            self.gpu_bar.setValue(round(data.gpu_percent or 0))
            self.gpu_value.setText(f"{data.gpu_percent:.0f}%" if data.gpu_percent is not None else "Недоступно")
            if data.gpu_percent is None:
                self.gpu_bar.setRange(0, 100)
            from ...system.monitor import SystemMonitor
            info = SystemMonitor.diagnostic_summary()
            self.system_details.setText(
                f"{info['os']} · Python {info['python']} · CPU {info['cpu']} · RAM {info['ram_gb']} GB"
            )
        except Exception:
            log.exception("System metrics refresh failed")

    def _build_camera_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        self.camera_preview = QLabel("Камера выключена")
        self.camera_preview.setAlignment(Qt.AlignCenter)
        self.camera_preview.setMinimumSize(480, 270)
        self.camera_preview.setStyleSheet("background: #090C16; border: 1px solid #343852; border-radius: 12px; color: #777D98;")
        layout.addWidget(self.camera_preview, 1)
        controls = QHBoxLayout()
        self.gesture_checkbox = QCheckBox("Распознавать жесты (MediaPipe)")
        self.gesture_checkbox.setChecked(False)
        self.gesture_checkbox.setToolTip("Пассивное распознавание жестов без управления компьютером.")
        self.mouse_control_checkbox = QCheckBox("Разрешить управление мышью жестами")
        self.mouse_control_checkbox.setChecked(False)
        self.mouse_control_checkbox.setEnabled(False)
        self.mouse_control_checkbox.setToolTip("Включайте только осознанно: указательный жест двигает курсор, pinch кликает, жест прокрутки скроллит.")
        self.gesture_checkbox.toggled.connect(self.mouse_control_checkbox.setEnabled)
        self.gesture_checkbox.toggled.connect(lambda checked: not checked and self.mouse_control_checkbox.setChecked(False))
        self.camera_button = QPushButton("Включить камеру")
        self.camera_button.setObjectName("Primary")
        self.camera_button.clicked.connect(self.toggle_camera)
        controls.addWidget(self.gesture_checkbox)
        controls.addWidget(self.mouse_control_checkbox)
        controls.addStretch(1)
        controls.addWidget(self.camera_button)
        layout.addLayout(controls)
        camera_source_note = "Используется сохранённый сетевой поток DroidCam." if self.camera_url else "Используется локальная камера по индексу из настроек."
        self.camera_status = QLabel("Камера запускается только после явного нажатия кнопки. " + camera_source_note)
        self.camera_status.setObjectName("Muted")
        self.camera_status.setWordWrap(True)
        layout.addWidget(self.camera_status)
        return page

    def toggle_camera(self) -> None:
        if self.camera_worker and self.camera_worker.isRunning():
            self.camera_worker.stop()
            self.camera_button.setEnabled(False)
            self.gesture_checkbox.setEnabled(False)
            self._set_camera_status("Останавливаю камеру и освобождаю устройство…")
            return
        camera_source = self.camera_url if self.camera_url else self.camera_index
        self.camera_worker = CameraWorker(
            camera_source, self, target_fps=self.camera_fps,
            frame_width=self.camera_width, frame_height=self.camera_height,
        )
        self.camera_worker.set_gestures_enabled(self.gesture_checkbox.isChecked())
        self.camera_worker.set_mouse_control_enabled(self.mouse_control_checkbox.isChecked())
        self.gesture_checkbox.setEnabled(False)
        self.mouse_control_checkbox.setEnabled(False)
        self.camera_worker.frame_ready.connect(self.show_frame)
        self.camera_worker.status_changed.connect(self._set_camera_status)
        self.camera_worker.gesture_detected.connect(self.show_gesture)
        self.camera_worker.failed.connect(self.camera_error)
        self.camera_worker.finished.connect(lambda w=self.camera_worker: self._camera_finished(w))
        self.camera_worker.finished.connect(self.camera_worker.deleteLater)
        self.camera_button.setText("Выключить камеру")
        self.camera_button.setEnabled(True)
        self._set_camera_status("Камера подключается…")
        self.camera_worker.start()

    def _camera_finished(self, worker: CameraWorker) -> None:
        if self.camera_worker is worker:
            self.camera_worker = None
        self.camera_button.setText("Включить камеру")
        self.camera_button.setEnabled(True)
        self.gesture_checkbox.setEnabled(True)
        self.mouse_control_checkbox.setEnabled(self.gesture_checkbox.isChecked())
        self._set_camera_status("Камера остановлена")
        self._maybe_finish_close()

    def show_frame(self, frame) -> None:
        pixmap = QPixmap.fromImage(frame)
        self.camera_preview.setPixmap(pixmap.scaled(self.camera_preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def _set_camera_status(self, message: str) -> None:
        self.camera_status.setText(str(message))
        self.camera_status_changed.emit(str(message))

    def show_gesture(self, gesture: str) -> None:
        if self.mouse_control_checkbox.isChecked():
            self._set_camera_status(f"Распознан жест: {gesture} · управление мышью разрешено")
        else:
            self._set_camera_status(f"Распознан жест: {gesture} · пассивный режим")

    def camera_error(self, message: str) -> None:
        self._set_camera_status(message)
        self.camera_button.setText("Включить камеру")

    def _build_control_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        note = QLabel("Доступны только действия из безопасного списка. Команды, введённые в чат, не выполняются автоматически.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        layout.addWidget(note)
        grid = QGridLayout()
        actions = [
            ("Проводник", "explorer"), ("Блокнот", "notepad"), ("Калькулятор", "calculator"),
        ]
        for index, (label, key) in enumerate(actions):
            button = QPushButton(label)
            button.clicked.connect(lambda checked=False, app=key: self._run_app(app))
            grid.addWidget(button, index // 2, index % 2)
        layout.addLayout(grid)
        row = QHBoxLayout()
        open_folder = QPushButton("Открыть выбранную папку…")
        open_folder.clicked.connect(self.choose_folder)
        open_home = QPushButton("Открыть домашнюю страницу Ollama")
        open_home.clicked.connect(lambda: self._run_url("https://ollama.com"))
        row.addWidget(open_folder)
        row.addWidget(open_home)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    def _run_app(self, app: str) -> None:
        try:
            self.controller.open_app(app)
        except ComputerControlError as exc:
            QMessageBox.warning(self, "Не удалось выполнить действие", str(exc))

    def _run_url(self, url: str) -> None:
        try:
            self.controller.open_url(url)
        except ComputerControlError as exc:
            QMessageBox.warning(self, "Не удалось открыть ссылку", str(exc))

    def choose_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Выберите папку")
        if path:
            try:
                self.controller.open_folder(path)
            except ComputerControlError as exc:
                QMessageBox.warning(self, "Не удалось открыть папку", str(exc))

    def _maybe_finish_close(self) -> None:
        if not self._close_pending or self._close_retry_scheduled:
            return
        monitor_running = self.monitor_worker and self.monitor_worker.isRunning()
        camera_running = self.camera_worker and self.camera_worker.isRunning()
        if not monitor_running and not camera_running:
            self._close_retry_scheduled = True
            QTimer.singleShot(0, self._finish_close_retry)

    def _finish_close_retry(self) -> None:
        self._close_retry_scheduled = False
        if self._close_pending:
            self.close()

    def closeEvent(self, event) -> None:
        running = []
        if self.monitor_worker and self.monitor_worker.isRunning():
            self.monitor_worker.stop()
            running.append("monitor")
        if self.camera_worker and self.camera_worker.isRunning():
            self.camera_worker.stop()
            running.append("camera")
        if running:
            self._close_pending = True
            self.camera_status.setText("Закрываю инструменты после освобождения потоков…")
            event.ignore()
            return
        event.accept()
        self.closed_ready.emit()
        self.deleteLater()
