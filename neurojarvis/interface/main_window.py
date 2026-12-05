from __future__ import annotations

import logging
import os
import tempfile
import threading
import time
from pathlib import Path

from PyQt5.QtCore import Qt, QTimer, QSize, QPropertyAnimation, QEasingCurve, pyqtSignal, QThreadPool
from PyQt5.QtGui import QKeySequence
from PyQt5.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMainWindow,
    QMessageBox, QPushButton, QFileDialog, QScrollArea, QSizePolicy, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget, QShortcut, QMenu, QGraphicsOpacityEffect, QCheckBox,
)

from ..ai.ollama_client import OllamaClient
from ..ai.workers import ChatWorker, ConnectionWorker
from ..agent.actions import ALLOWED_TOOLS
from ..application.mode_router import ModeRequest
from ..domain.models import AppMode
from ..config import AppConfig, ConfigStore
from ..core.lifecycle import WorkerRegistry, is_widget_visible
from ..storage.database import ChatStore
from ..system.performance import detect_hardware, resolve_performance_policy, effective_ai_settings
from ..system.actions import (
    configure_browser, is_fast_command_candidate, parse_and_execute_ai_actions,
    active_action_plan_threads, cancel_action_plans,
)
from ..system.worker import FastCommandWorker, MonitorWorker
from ..voice.workers import SpeechRecognitionWorker, TextToSpeechWorker
from .dialogs.settings_dialog import SettingsDialog
from .dialogs.tools_dialog import ToolsDialog
from .theme import APP_QSS
from .widgets.message_bubble import MessageBubble
from .widgets.orb import AIOrb
from .widgets.flow_layout import FlowLayout
from .widgets.button_animations import install_button_animations
from .neuroos import NeuroOSDialog
from .mode_workspaces import ProgrammingWorkspace, EnglishWorkspace, ServiceWorker

log = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "Ты NeuroJarvis — локальный интеллектуальный агент Windows 11. Отвечай на русском языке. "
    "Когда пользователь просит выполнить действие на компьютере или в интернете, сначала составь "
    "логическую последовательность из нескольких шагов, затем в конце ответа выведи ровно один "
    "блок [STEPS: [...]] с валидным JSON-массивом. В обычных вопросах STEPS не добавляй.\n\n"
    "КРИТИЧЕСКИЙ ФОРМАТ: каждый элемент массива — объект вида {\"do\": \"имя_действия\", ...}. "
    "Не используй Markdown вокруг JSON, комментарии, trailing commas или текст после закрывающего блока. "
    "Поддерживается также формат tool/args, но предпочитай do с параметрами на верхнем уровне. "
    "За один план не более 12 шагов. Не добавляй шаг, если он не нужен. Не утверждай, что действие выполнено, "
    "пока исполнитель не вернул результат; формулируй ответ как намерение.\n\n"
    f"ЕДИНЫЙ СПИСОК ДЕЙСТВИЙ (синхронизирован с ActionValidator): {', '.join(ALLOWED_TOOLS)}.\n\n"
    "СХЕМА ДЕЙСТВИЙ И ПАРАМЕТРЫ:\n"
    '- {"do":"open_url","url":"https://example.com"} — открыть точную HTTP/HTTPS-ссылку.\n'
    '- {"do":"open_site","name":"YouTube или название/домен сайта"} — открыть сайт по названию или домену.\n'
    '- {"do":"open_app","name":"Steam / Блокнот / Диспетчер задач / название приложения или игры"} — запустить приложение по ярлыку Пуска/Рабочего стола или стандартному пути. Не генерируй команды shell.\n'
    '- {"do":"open_folder","path":"C:/Users/Public"} — открыть существующую папку.\n'
    '- {"do":"search_web","query":"запрос"} — поиск в DuckDuckGo; search_google, search_kinopoisk, search_youtube — соответствующий поиск.\n'
    '- {"do":"search_youtube_play","query":"название видео"} — найти и попробовать запустить первое видео на YouTube.\n'
    '- {"do":"watch_smart","query":"название фильма/видео","season":1,"episode":2,"fullscreen":true} — поиск страницы с плеером и попытка запуска. season/episode добавляй только когда они явно названы.\n'
    '- {"do":"pause"} / {"do":"play"} / {"do":"fullscreen"} — управление текущим видео.\n'
    '- {"do":"seek","seconds":-30} или {"do":"seek_minutes","minutes":10} — перемотка; минус означает назад.\n'
    '- {"do":"volume","direction":"up|down|mute|unmute","amount":5,"target":"system|video"} — системная громкость или громкость HTML-видеоплеера.\n'
    '- {"do":"close_tab"} — закрыть текущую вкладку. {"do":"close_window","name":"необязательно","force":false} — обычное закрытие окна; force:true допускается только после явной просьбы пользователя принудительно закрыть зависшее приложение, затем появится подтверждение.\n'
    '- {"do":"close_app","name":"название окна приложения","force":false} — мягко закрыть окно приложения. {"do":"close_process","name":"имя.exe"} — принудительное завершение с обязательным окном подтверждения; предлагай его только по явной просьбе пользователя. Не трогай системные процессы.\n'
    '- {"do":"click_rel","x":0.5,"y":0.5} — клик в относительных координатах экрана 0..1. {"do":"type","text":"текст"} — вставить текст.\n'
    '- {"do":"press","key":"f"} / {"do":"hotkey","keys":["ctrl","w"]} — клавиша или комбинация. {"do":"scroll","amount":-500} — прокрутка.\n'
    '- {"do":"wait","sec":2} — пауза до 25 секунд. {"do":"screenshot"} — сохранить снимок экрана.\n'
    '- {"do":"switch_window"} — Alt+Tab. {"do":"minimize_all"} — показать рабочий стол. {"do":"lock_pc"} — заблокировать Windows.\n'
    '- {"do":"shutdown"} / {"do":"restart"} — запланировать выключение/перезагрузку только после отдельного подтверждения в диалоге. {"do":"cancel_shutdown"} — отменить запланированное выключение.\n\n'
    "ПРАВИЛА ПЛАНИРОВАНИЯ:\n"
    "1. Для сложной просьбы разбей задачу на правильный порядок действий: открыть сайт/приложение → поиск → запуск → полноэкранный режим.\n"
    "2. Для обычной команды паузы, перемотки, громкости или закрытия не добавляй лишние поисковые шаги.\n"
    "3. Не запускай произвольные .exe, PowerShell или cmd-команды, не выдумывай пути и URL. Ищи приложение через open_app.\n"
    "4. Не пытайся обходить CAPTCHA, антибот-защиту, авторизацию или платный доступ. При проверке оставь страницу открытой и сообщи, что требуется действие пользователя.\n"
    "5. Если первый сайт или плеер не сработал, используй обычный резервный поиск на YouTube, Rutube или VK Видео. Не сообщай об успехе, пока не получен результат.\n"
    "6. Примеры: включить фильм → watch_smart; открыть Блокнот и напечатать текст → open_app, затем type; пауза → pause; 10 минут вперёд → seek_minutes с minutes:10; сайт → open_site.\n"
    "7. Для свободной голосовой формулировки извлеки смысл, название, сезон/серию, направление и величину перемотки. Если действие неоднозначно или разрушительно, не выдумывай параметры.\n"
)


class ToastNotification(QFrame):
    """Small non-blocking overlay used for transient errors and confirmations."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("NeuroToast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setStyleSheet(
            "QFrame#NeuroToast { background:#20263A; border:1px solid #62548B; border-radius:12px; }"
            "QLabel { color:#F3F0FF; font-size:12px; padding:10px 14px; }"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 0, 2, 0)
        self.label = QLabel("")
        self.label.setWordWrap(True)
        self.label.setMaximumWidth(420)
        layout.addWidget(self.label)
        self.effect = QGraphicsOpacityEffect(self)
        self.effect.setOpacity(0.0)
        self.setGraphicsEffect(self.effect)
        self.animation = QPropertyAnimation(self.effect, b"opacity", self)
        self.animation.setDuration(190)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.hide_timer = QTimer(self)
        self.hide_timer.setSingleShot(True)
        self.hide_timer.timeout.connect(self._fade_out)
        self.animation.finished.connect(self._finish_fade)
        self._hide_after_animation = False
        self.hide()

    def show_message(self, message: str, duration: int = 4200, level: str = "info") -> None:
        border = {"error": "#A94D68", "success": "#477E74", "warning": "#9A7944"}.get(level, "#62548B")
        self.setStyleSheet(
            f"QFrame#NeuroToast {{ background:#20263A; border:1px solid {border}; border-radius:12px; }}"
            "QLabel { color:#F3F0FF; font-size:12px; padding:10px 14px; }"
        )
        self.label.setText(str(message)[:420])
        self.adjustSize()
        self.resize(min(max(self.sizeHint().width(), 260), 450), self.sizeHint().height())
        parent = self.parentWidget()
        if parent is not None:
            self.move(max(12, parent.width() - self.width() - 24), 22)
        self._hide_after_animation = False
        self.hide_timer.stop()
        self.animation.stop()
        self.effect.setOpacity(0.0)
        self.show()
        self.raise_()
        self.animation.setStartValue(0.0)
        self.animation.setEndValue(1.0)
        self.animation.start()
        self.hide_timer.start(max(1000, duration))

    def _fade_out(self) -> None:
        self._hide_after_animation = True
        self.animation.stop()
        self.animation.setStartValue(self.effect.opacity())
        self.animation.setEndValue(0.0)
        self.animation.start()

    def _finish_fade(self) -> None:
        if self._hide_after_animation:
            self.hide()
            self._hide_after_animation = False


class ChatInput(QTextEdit):
    send_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChatInput")
        self.setPlaceholderText("Напишите сообщение NeuroJarvis…  (Ctrl + Enter — отправить)")
        self.setMinimumHeight(72)
        self.setMaximumHeight(116)
        self.setAcceptRichText(False)
        self.setTabChangesFocus(True)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
            self.send_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class MainWindow(QMainWindow):
    closed_ready = pyqtSignal()
    action_feedback = pyqtSignal(str)
    confirmation_requested = pyqtSignal(str, object)

    def __init__(self, config: AppConfig, config_store: ConfigStore, chat_store: ChatStore, app_context=None) -> None:
        super().__init__()
        self.action_feedback.connect(self._on_action_feedback)
        self.confirmation_requested.connect(self._show_action_confirmation)
        self.config = config
        self.config_store = config_store
        self.chat_store = chat_store
        self.app_context = app_context
        if self.app_context is not None:
            self.app_context.tool_registry.confirmation_callback = self._request_action_confirmation
        self.current_chat_id: str | None = None
        self.pending_image: str | None = None
        self._last_user_prompt: str = ""
        self._last_user_image: str | None = None
        self._chat_worker: ChatWorker | None = None
        self._fast_command_worker: FastCommandWorker | None = None
        self._fast_command_bubble: MessageBubble | None = None
        self._fast_command_chat_id: str | None = None
        self._settings_dialog: SettingsDialog | None = None
        self._connection_worker: ConnectionWorker | None = None
        self._voice_worker: SpeechRecognitionWorker | None = None
        self._tts_worker: TextToSpeechWorker | None = None
        self._voice_route_worker: ServiceWorker | None = None
        self._video_resume_available = False
        self._tools_dialog: ToolsDialog | None = None
        self._neuroos_dialog: NeuroOSDialog | None = None
        self._assistant_bubble: MessageBubble | None = None
        self._assistant_buffer = ""
        self._pending_tokens = ""
        self._assistant_message_id: int | None = None
        self._request_outcome = ""
        self._pending_action_speech: list[str] = []
        self._close_pending = False
        self._close_waiting_ids: set[int] = set()
        self._close_retry_scheduled = False
        self._connection_check_pending = False

        # --- антиэхо для микрофона Vosk ---
        self._echo_blocked_until: float = 0.0

        self._workers = WorkerRegistry()
        self._user_reduced_motion = False
        self.performance_hardware = None
        self.performance_policy = None
        self.setWindowTitle("NeuroJarvis OS 2.0")
        self.setMinimumSize(QSize(1040, 700))
        self.resize(1380, 860)
        self.setStyleSheet(APP_QSS)

        self._build_ui()
        self.toast = ToastNotification(self)
        self._button_animator = install_button_animations(self)
        self._apply_performance_profile()
        try:
            configure_browser(self.config.browser_profile_dir, self.config.browser_executable_path)
        except Exception as exc:
            log.exception("Browser preferences could not be applied at startup")
            self.statusBar().showMessage(f"Настройки браузера не применены: {exc}", 8000)
        self._bind_shortcuts()
        self._refresh_chat_list()
        monitor_interval = self.performance_policy.monitor_interval_seconds if self.performance_policy else 2.5
        self._monitor_worker = MonitorWorker(monitor_interval, self)
        self._monitor_worker.snapshot_ready.connect(self._update_status_metrics)
        self._monitor_worker.start()
        self._workers.register(self._monitor_worker)
        self._start_connection_check()
        self.statusBar().showMessage("Локальная рабочая среда готова · ожидаю подключения Ollama")
        self._apply_dark_titlebar()
        self._play_entrance_animation()

    def _play_entrance_animation(self) -> None:
        if self.performance_policy is not None and not self.performance_policy.animations_enabled:
            self.setWindowOpacity(1.0)
            return
        try:
            self.setWindowOpacity(0.0)
            self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
            self._fade_anim.setDuration(320)
            self._fade_anim.setStartValue(0.0)
            self._fade_anim.setEndValue(1.0)
            self._fade_anim.setEasingCurve(QEasingCurve.OutCubic)
            self._fade_anim.start()
        except Exception:
            self.setWindowOpacity(1.0)

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(14, 14, 14, 10)
        outer.setSpacing(13)

        self.sidebar = QFrame()
        self.sidebar.setObjectName("Sidebar")
        self.sidebar.setFixedWidth(222)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(14, 18, 14, 14)
        side.setSpacing(9)

        logo = QHBoxLayout()
        logo_mark = QLabel("◈")
        logo_mark.setStyleSheet("color: #B49AFF; font-size: 30px; font-weight: 700;")
        logo_name = QLabel("NEUROJARVIS")
        logo_name.setObjectName("Brand")
        logo.addWidget(logo_mark)
        logo.addWidget(logo_name)
        logo.addStretch(1)
        side.addLayout(logo)

        self.new_chat_button = QPushButton("＋   Новый чат")
        self.new_chat_button.setObjectName("Primary")
        self.new_chat_button.setMinimumHeight(42)
        self.new_chat_button.clicked.connect(self.new_chat)
        side.addWidget(self.new_chat_button)

        mode_label = QLabel("WORKSPACES")
        mode_label.setObjectName("Eyebrow")
        side.addWidget(mode_label)
        self.assistant_mode_button = QPushButton("◉   Assistant Mode")
        self.programming_mode_button = QPushButton("⌘   Programming Mode")
        self.english_mode_button = QPushButton("文   English Mode")
        for mode_button in (self.assistant_mode_button, self.programming_mode_button, self.english_mode_button):
            mode_button.setObjectName("SidebarAction")
            mode_button.setMinimumHeight(38)
            side.addWidget(mode_button)
        self.assistant_mode_button.clicked.connect(lambda: self.activate_workspace_mode("assistant"))
        self.programming_mode_button.clicked.connect(lambda: self.activate_workspace_mode("programming"))
        self.english_mode_button.clicked.connect(lambda: self.activate_workspace_mode("english"))

        recent_header = QHBoxLayout()
        recent_label = QLabel("НЕДАВНИЕ")
        recent_label.setObjectName("Eyebrow")
        recent_header.addWidget(recent_label)
        recent_header.addStretch(1)
        side.addLayout(recent_header)
        self.history_list = QListWidget()
        self.history_list.setSpacing(3)
        self.history_list.setStyleSheet(
            "QListWidget { background: transparent; border: 0; outline: 0; color: #AEB1C7; }"
            "QListWidget::item { padding: 9px 8px; border-radius: 8px; }"
            "QListWidget::item:hover { background: #23233A; color: white; }"
            "QListWidget::item:selected { background: #342448; color: white; border: 1px solid #63447F; }"
        )
        self.history_list.itemClicked.connect(self._on_history_clicked)
        self.history_list.setContextMenuPolicy(Qt.CustomContextMenu)
        self.history_list.customContextMenuRequested.connect(self._history_context_menu)
        side.addWidget(self.history_list, 1)

        self.tools_button = QPushButton("⌘   Инструменты и система")
        self.tools_button.setObjectName("SidebarAction")
        self.tools_button.clicked.connect(self.open_tools)
        side.addWidget(self.tools_button)
        self.neuroos_button = QPushButton("◈   Neuro Desktop")
        self.neuroos_button.setObjectName("SidebarAction")
        self.neuroos_button.clicked.connect(self.open_neuroos)
        side.addWidget(self.neuroos_button)
        self.settings_button = QPushButton("⚙   Настройки")
        self.settings_button.setObjectName("SidebarAction")
        self.settings_button.clicked.connect(self.open_settings)
        side.addWidget(self.settings_button)
        self.reduced_motion_toggle = QCheckBox("Уменьшить анимацию")
        self.reduced_motion_toggle.setToolTip("Отключает постоянную анимацию сферы и эффекты наведения")
        self.reduced_motion_toggle.toggled.connect(self._set_reduced_motion)
        side.addWidget(self.reduced_motion_toggle)

        profile = QFrame()
        profile.setObjectName("GlassCard")
        profile_layout = QVBoxLayout(profile)
        profile_layout.setContentsMargins(11, 10, 11, 10)
        profile_title = QLabel("LOCAL AI CORE")
        profile_title.setStyleSheet("color: #BCA8E8; font-size: 9px; font-weight: 700; letter-spacing: 1px;")
        profile_desc = QLabel("Ollama · Silero · Vision")
        profile_desc.setObjectName("Muted")
        profile_desc.setWordWrap(True)
        profile_layout.addWidget(profile_title)
        profile_layout.addWidget(profile_desc)
        side.addWidget(profile)
        outer.addWidget(self.sidebar)

        self.surface = QFrame()
        self.surface.setObjectName("MainSurface")
        main_layout = QVBoxLayout(self.surface)
        main_layout.setContentsMargins(20, 13, 20, 15)
        main_layout.setSpacing(11)

        topbar = QHBoxLayout()
        self.header_orb = AIOrb()
        self.header_orb.setMinimumSize(44, 44)
        self.header_orb.setMaximumSize(52, 52)
        topbar.addWidget(self.header_orb)
        title_area = QVBoxLayout()
        title = QLabel("NEUROJARVIS  /  LOCAL WORKSPACE")
        title.setObjectName("Eyebrow")
        subtitle = QLabel("Ваш персональный AI")
        subtitle.setStyleSheet("font-size: 14px; font-weight: 600; color: #E8E8F4;")
        title_area.addWidget(title)
        title_area.addWidget(subtitle)
        topbar.addLayout(title_area)
        topbar.addStretch(1)
        mode_caption = QLabel("РЕЖИМ")
        mode_caption.setObjectName("Eyebrow")
        topbar.addWidget(mode_caption)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Общий", "general")
        self.mode_combo.addItem("Программирование", "coding")
        self.mode_combo.addItem("Планирование", "planning")
        self.mode_combo.setMinimumWidth(92)
        self.mode_combo.setMaximumWidth(116)
        self.mode_combo.setToolTip("Режим меняет системные инструкции модели")
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        topbar.addWidget(self.mode_combo)
        self.global_voice_button = QPushButton("🎙 Микрофон")
        self.global_voice_button.setObjectName("Ghost")
        self.global_voice_button.setToolTip("Начать или остановить голосовой ввод в активном режиме")
        self.global_voice_button.clicked.connect(self.toggle_voice_input)
        topbar.addWidget(self.global_voice_button)
        self.voice_state_label = QLabel("Голос · ожидание")
        self.voice_state_label.setObjectName("Muted")
        self.voice_state_label.setMaximumWidth(185)
        self.voice_state_label.setToolTip("Состояние микрофона и субтитры распознанной фразы")
        topbar.addWidget(self.voice_state_label)
        self.stop_voice_button = QPushButton("■")
        self.stop_voice_button.setObjectName("Danger")
        self.stop_voice_button.setToolTip("Прервать распознавание или воспроизведение голоса")
        self.stop_voice_button.clicked.connect(self.stop_voice_io)
        topbar.addWidget(self.stop_voice_button)
        self.camera_indicator = QLabel("CAMERA · OFF")
        self.camera_indicator.setObjectName("Muted")
        self.camera_indicator.setToolTip("Состояние камеры и распознавания жестов")
        topbar.addWidget(self.camera_indicator)
        self.camera_button = QPushButton("◎ Камера")
        self.camera_button.setObjectName("Ghost")
        self.camera_button.setToolTip("Открыть панель камеры и жестов")
        self.camera_button.clicked.connect(self.open_camera_tools)
        topbar.addWidget(self.camera_button)
        self.resume_video_button = QPushButton("▶ Видео")
        self.resume_video_button.setObjectName("Ghost")
        self.resume_video_button.setToolTip("Продолжить видео только в управляемой браузерной сессии NeuroJarvis")
        self.resume_video_button.setEnabled(False)
        self.resume_video_button.clicked.connect(self.resume_managed_video)
        topbar.addWidget(self.resume_video_button)
        model_caption = QLabel("MODEL")
        model_caption.setObjectName("Eyebrow")
        topbar.addWidget(model_caption)
        self.model_combo = QComboBox()
        self.model_combo.setEditable(True)
        self.model_combo.setMinimumWidth(150)
        self.model_combo.setMaximumWidth(230)
        self.model_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.model_combo.addItem(self.config.model)
        self.model_combo.setCurrentText(self.config.model)
        self.model_combo.activated[str].connect(self._select_model)
        topbar.addWidget(self.model_combo)
        self.ollama_status = QLabel("● Проверка")
        self.ollama_status.setMinimumWidth(74)
        self.ollama_status.setMaximumWidth(112)
        self.ollama_status.setToolTip("Состояние локального сервера Ollama")
        self.ollama_status.setStyleSheet("color: #D7B978; font-size: 11px; padding: 0 5px;")
        topbar.addWidget(self.ollama_status)
        top_settings = QPushButton("⚙")
        top_settings.setObjectName("Ghost")
        top_settings.setToolTip("Настройки Ollama и голоса")
        top_settings.clicked.connect(self.open_settings)
        topbar.addWidget(top_settings)
        main_layout.addLayout(topbar)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_welcome_page())
        self.pages.addWidget(self._build_chat_page())
        if self.app_context is not None:
            self.programming_workspace = ProgrammingWorkspace(self.app_context, self._workspace_notify, self)
            self.english_workspace = EnglishWorkspace(self.app_context, self._workspace_notify, self)
            self.pages.addWidget(self.programming_workspace)
            self.pages.addWidget(self.english_workspace)
            self.english_workspace.voice_turn_finished.connect(self._on_english_voice_turn_finished)
            self.english_workspace.voice_speech_started.connect(self._on_english_speech_started)
            self.english_workspace.voice_speech_finished.connect(self._on_english_speech_finished)
        else:
            self.programming_workspace = None
            self.english_workspace = None
        main_layout.addWidget(self.pages, 1)
        input_frame = QFrame()
        self.input_frame = input_frame
        input_frame.setObjectName("InputGlass")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(13, 9, 13, 9)
        input_layout.setSpacing(6)
        attachment_row = QHBoxLayout()
        self.attachment_label = QLabel("")
        self.attachment_label.setObjectName("Muted")
        self.attachment_label.hide()
        self.clear_attachment_button = QPushButton("×")
        self.clear_attachment_button.setObjectName("Ghost")
        self.clear_attachment_button.setFixedWidth(34)
        self.clear_attachment_button.setToolTip("Убрать вложение")
        self.clear_attachment_button.clicked.connect(self._clear_attachment)
        self.clear_attachment_button.hide()
        attachment_row.addWidget(self.attachment_label, 1)
        attachment_row.addWidget(self.clear_attachment_button)
        input_layout.addLayout(attachment_row)
        self.chat_input = ChatInput()
        self.chat_input.send_requested.connect(self.send_message)
        input_layout.addWidget(self.chat_input)
        controls = FlowLayout(spacing=7)
        attach = QPushButton("＋  Изображение")
        attach.setObjectName("Ghost")
        attach.setToolTip("Прикрепить картинку с диска")
        attach.clicked.connect(self.attach_image)
        self.screen_button = QPushButton("🖥  Экран")
        self.screen_button.setObjectName("Ghost")
        self.screen_button.setToolTip("Сделать снимок экрана и отправить нейросети на анализ")
        self.screen_button.clicked.connect(self.capture_screen)
        self.voice_button = QPushButton("◉  Голос")
        self.voice_button.setObjectName("Ghost")
        self.voice_button.setToolTip("Включить голосовой ввод (Vosk)")
        self.voice_button.clicked.connect(self.toggle_voice_input)
        self.auto_voice_button = QPushButton("⚡  Авто-диалог")
        self.auto_voice_button.setObjectName("Ghost")
        self.auto_voice_button.setCheckable(True)
        self.auto_voice_button.setToolTip("Автоматически отправлять распознанную речь без нажатия кнопки")
        self.auto_voice_button.setChecked(bool(self.config.auto_dialog))
        self.auto_voice_button.toggled.connect(self._on_auto_voice_toggled)
        self.mode_badge = QLabel("●  LOCAL OLLAMA")
        self.mode_badge.setToolTip("Запросы отправляются на настроенный сервер Ollama")
        self.mode_badge.setStyleSheet(
            "color: #A9B7D8; background: #171B2A; border: 1px solid #383D56; "
            "border-radius: 10px; padding: 9px 12px; font-size: 10px; font-weight: 600;"
        )
        controls.addWidget(attach)
        controls.addWidget(self.screen_button)
        controls.addWidget(self.voice_button)
        controls.addWidget(self.auto_voice_button)
        controls.addWidget(self.mode_badge)
        self.retry_button = QPushButton("↻  Повторить")
        self.retry_button.setObjectName("Ghost")
        self.retry_button.setToolTip("Повторить последний запрос")
        self.retry_button.setEnabled(False)
        self.retry_button.clicked.connect(self.retry_last_message)
        controls.addWidget(self.retry_button)
        self.stop_button = QPushButton("■  Остановить")
        self.stop_button.setObjectName("Danger")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop_generation)
        controls.addWidget(self.stop_button)
        self.send_button = QPushButton("Отправить  ➤")
        self.send_button.setObjectName("Primary")
        self.send_button.setMinimumWidth(120)
        self.send_button.clicked.connect(self.send_message)
        controls.addWidget(self.send_button)
        input_layout.addLayout(controls)
        main_layout.addWidget(input_frame)
        outer.addWidget(self.surface, 1)
        self.cpu_status = QLabel("CPU —")
        self.ram_status = QLabel("RAM —")
        self.gpu_status = QLabel("GPU —")
        for label in (self.cpu_status, self.ram_status, self.gpu_status):
            label.setStyleSheet("color: #9BA0B9; padding: 0 12px; font-size: 10px;")
            self.statusBar().addPermanentWidget(label)
        self._flush_timer = QTimer(self)
        self._flush_timer.setInterval(80)
        self._flush_timer.timeout.connect(self._flush_stream_buffer)

    def _set_reduced_motion(self, enabled: bool) -> None:
        self._user_reduced_motion = bool(enabled)
        self._apply_visual_performance()
        self.statusBar().showMessage(
            "Режим уменьшенной анимации включён" if enabled else "Пользовательское уменьшение анимации выключено", 2500
        )

    def _apply_visual_performance(self) -> None:
        policy = self.performance_policy
        if policy is None:
            return
        reduced = self._user_reduced_motion or not policy.animations_enabled
        for orb_name in ("header_orb", "welcome_orb"):
            orb = getattr(self, orb_name, None)
            if orb is not None:
                orb.set_performance_fps(policy.orb_fps)
                orb.set_reduced_motion(reduced)
        animator = getattr(self, "_button_animator", None)
        if animator is not None:
            animator.set_enabled(not reduced)

    def _screen_dimensions(self) -> tuple[int, int] | None:
        app = QApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        if screen is None:
            return None
        size = screen.size()
        return int(size.width()), int(size.height())

    def _apply_performance_profile(self) -> None:
        """Apply the selected adaptive policy without changing persisted AI settings."""
        hardware = detect_hardware(self._screen_dimensions())
        hardware, policy = resolve_performance_policy(self.config.performance_profile, hardware)
        self.performance_hardware = hardware
        self.performance_policy = policy
        try:
            QThreadPool.globalInstance().setMaxThreadCount(policy.max_background_threads)
        except Exception:
            log.debug("Could not change Qt global thread-pool limit", exc_info=True)
        self._apply_visual_performance()
        monitor_worker = getattr(self, "_monitor_worker", None)
        if monitor_worker is not None and monitor_worker.isRunning():
            monitor_worker.set_interval_seconds(policy.monitor_interval_seconds)
        self._sync_ai_core_settings()
        self.statusBar().showMessage(
            f"Профиль производительности: {policy.profile.value.upper()} · {policy.explanation}", 6000
        )

    def _workspace_notify(self, message: str, level: str = "info") -> None:
        """Present workspace feedback without coupling mode widgets to ToastNotification."""
        if hasattr(self, "toast"):
            self.toast.show_message(message, level=level)
        else:
            self.statusBar().showMessage(str(message), 6000)

    def activate_workspace_mode(self, mode: str) -> None:
        """Switch the visible workspace without restarting the shared application."""
        indexes = {"assistant": 0, "programming": 2, "english": 3}
        if mode not in indexes or indexes[mode] >= self.pages.count():
            self._workspace_notify("Этот режим недоступен: backend-контекст не подключён.", "warning")
            return
        self.pages.setCurrentIndex(indexes[mode])
        self.input_frame.setVisible(mode == "assistant")
        if self.app_context is not None:
            try:
                self.app_context.mode_router.switch_mode(mode)
                self.app_context.state.set_activity(status="LEARNING" if mode != "assistant" else "IDLE")
                self.app_context.state.set_flag("LEARNING", mode != "assistant")
                self.app_context.events.publish("runtime.mode.activated", {"mode": mode}, mode)
            except Exception:
                log.exception("Could not switch shared application mode")
        buttons = {
            "assistant": self.assistant_mode_button,
            "programming": self.programming_mode_button,
            "english": self.english_mode_button,
        }
        for key, button in buttons.items():
            button.setProperty("activeMode", key == mode)
            button.style().unpolish(button)
            button.style().polish(button)
        self.statusBar().showMessage({
            "assistant": "Assistant Mode · локальный AI и управление Windows",
            "programming": "Programming Mode · Python Learning Studio",
            "english": "English Mode · разговорная практика",
        }[mode], 3500)

    def _on_auto_voice_toggled(self, checked: bool) -> None:
        self.config.auto_dialog = bool(checked)
        try:
            self.config_store.save(self.config)
        except Exception:
            log.exception("Could not persist auto-dialog preference")
        if checked:
            self.auto_voice_button.setStyleSheet(
                "background: #392451; color: #FFFFFF; border: 1px solid #8A5CC7; font-weight: 600;"
            )
            self.statusBar().showMessage("Режим «Авто-диалог» включён: фразы отправляются автоматически", 3500)
        else:
            self.auto_voice_button.setStyleSheet("")
            self.statusBar().showMessage("Режим «Авто-диалог» выключен", 2500)

    def capture_screen(self) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            return
        self.statusBar().showMessage("Делаю снимок экрана…")
        self.showMinimized()
        QTimer.singleShot(280, self._finish_screen_capture)

    def _finish_screen_capture(self) -> None:
        try:
            screen = QApplication.primaryScreen()
            if screen is None:
                raise RuntimeError("Экран недоступен")
            pixmap = screen.grabWindow(0)
            cache_dir = Path(os.getenv("LOCALAPPDATA", ".")) / "NeuroJarvisOS" / "screenshots"
            cache_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(prefix="screen", suffix=".png", dir=str(cache_dir))
            os.close(fd)
            pixmap.save(tmp_path, "PNG")
            self.pending_image = tmp_path
            self.attachment_label.setText(f"🖥  Снимок экрана ({pixmap.width()}×{pixmap.height()})")
            self.attachment_label.show()
            self.clear_attachment_button.show()
            if not self.chat_input.toPlainText().strip():
                self.chat_input.setPlainText("Посмотри на мой экран и помоги разобраться с тем, что здесь открыто.")
            self.statusBar().showMessage("Снимок экрана прикреплён — нажмите «Отправить»", 4000)
        except Exception as exc:
            log.exception("Screen capture failed")
            QMessageBox.warning(self, "Снимок экрана", f"Не удалось сделать скриншот: {exc}")
        finally:
            self.showNormal()
            self.raise_()
            self.activateWindow()
            self.chat_input.setFocus()

    def retry_last_message(self) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            return
        if not self._last_user_prompt:
            return
        self.chat_input.setPlainText(self._last_user_prompt)
        if self._last_user_image and Path(self._last_user_image).exists():
            self.pending_image = self._last_user_image
            self.attachment_label.setText(f"▧  {Path(self._last_user_image).name}")
            self.attachment_label.show()
            self.clear_attachment_button.show()
        self.send_message()

    def _set_orb_state(self, state: str) -> None:
        self.welcome_orb.set_state(state)
        self.header_orb.set_state(state)

    def _build_welcome_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 18, 0, 14)
        layout.addStretch(2)
        center = QVBoxLayout()
        center.setSpacing(8)
        self.welcome_orb = AIOrb()
        center.addWidget(self.welcome_orb, 0, Qt.AlignHCenter)
        title = QLabel("Ваш когнитивный AI-напарник")
        title.setObjectName("WelcomeTitle")
        title.setAlignment(Qt.AlignCenter)
        center.addWidget(title)
        tagline = QLabel("Локальный интеллект · Голосовое управление · Vision и жесты")
        tagline.setObjectName("Muted")
        tagline.setAlignment(Qt.AlignCenter)
        center.addWidget(tagline)
        layout.addLayout(center)
        layout.addSpacing(24)
        quicks = QHBoxLayout()
        quicks.setSpacing(12)
        for title_text, description, prompt in (
            ("⌘  Объяснить код", "Разберу логику, ошибки и структуру фрагмента.", "Помоги разобраться с кодом. Сначала объясни общую идею, затем разбери важные части."),
            ("◷  Составить план", "Преобразую цель в последовательные шаги.", "Помоги составить реалистичный пошаговый план для моей задачи. Сначала уточни недостающие вводные."),
            ("✧  Развить идею", "Помогу структурировать замысел и оценить варианты.", "Помоги развить идею: выдели цель, предположения, риски и возможные следующие шаги."),
        ):
            button = QPushButton(f"{title_text}\n\n{description}")
            button.setObjectName("QuickAction")
            button.setMinimumHeight(104)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.clicked.connect(lambda checked=False, value=prompt: self._use_quick_prompt(value))
            quicks.addWidget(button, 1)
        layout.addLayout(quicks)
        layout.addStretch(2)
        note = QLabel("Подключение к локальному серверу Ollama выполняется в фоне")
        note.setAlignment(Qt.AlignCenter)
        note.setObjectName("Muted")
        layout.addWidget(note)
        return page

    def _build_chat_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        self.chat_scroll = QScrollArea()
        self.chat_scroll.setWidgetResizable(True)
        self.chat_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.chat_content = QWidget()
        self.chat_content_layout = QVBoxLayout(self.chat_content)
        self.chat_content_layout.setContentsMargins(4, 8, 4, 14)
        self.chat_content_layout.setSpacing(2)
        self.chat_content_layout.addStretch(1)
        self.chat_scroll.setWidget(self.chat_content)
        layout.addWidget(self.chat_scroll)
        return page

    def _bind_shortcuts(self) -> None:
        self._shortcuts = []
        for sequence, callback in (
            ("Ctrl+N", self.new_chat),
            ("Ctrl+Enter", self.send_message),
            ("Escape", self.stop_generation),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(callback)
            self._shortcuts.append(shortcut)

        self._neuroos_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Space"), self)
        self._neuroos_shortcut.activated.connect(self.open_neuroos)

    def _use_quick_prompt(self, prompt: str) -> None:
        self.chat_input.setPlainText(prompt)
        self.chat_input.setFocus()

    def new_chat(self) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            QMessageBox.information(self, "Запрос выполняется", "Сначала остановите текущую генерацию.")
            return
        record = self.chat_store.create_chat(self.config.model)
        self.current_chat_id = record.id
        self._clear_attachment()
        self.chat_input.clear()
        self._clear_chat_view()
        self.pages.setCurrentIndex(0)
        self.input_frame.show()
        if self.app_context is not None:
            self.app_context.mode_router.switch_mode("assistant")
        self._refresh_chat_list(select_id=record.id)
        self.statusBar().showMessage("Создан новый локальный диалог", 3000)
        self.chat_input.setFocus()

    def _refresh_chat_list(self, select_id: str | None = None) -> None:
        self.history_list.blockSignals(True)
        self.history_list.clear()
        selected = None
        for chat in self.chat_store.list_chats(80, mode="assistant"):
            item = QListWidgetItem(chat.title)
            item.setData(Qt.UserRole, chat.id)
            item.setToolTip(f"Обновлён: {chat.updated_at} (ПКМ — удалить)")
            self.history_list.addItem(item)
            if chat.id == (select_id or self.current_chat_id):
                selected = item
        if selected:
            self.history_list.setCurrentItem(selected)
        self.history_list.blockSignals(False)

    def _on_history_clicked(self, item: QListWidgetItem) -> None:
        chat_id = item.data(Qt.UserRole)
        if chat_id:
            self._load_chat(str(chat_id))

    def _history_context_menu(self, position) -> None:
        item = self.history_list.itemAt(position)
        if item is None:
            return
        menu = QMenu(self)
        open_action = menu.addAction("Открыть чат")
        delete_action = menu.addAction("Удалить чат")
        chosen = menu.exec(self.history_list.mapToGlobal(position))
        if chosen is open_action:
            self._load_chat(str(item.data(Qt.UserRole)))
        elif chosen is delete_action:
            chat_id = str(item.data(Qt.UserRole))
            if self._chat_worker and self._chat_worker.isRunning():
                QMessageBox.information(self, "Запрос выполняется", "Остановите генерацию перед удалением чата.")
                return
            answer = QMessageBox.question(self, "Удалить чат", "Удалить диалог и его сообщения из локальной базы?")
            if answer == QMessageBox.Yes:
                self.chat_store.delete_chat(chat_id)
                if self.current_chat_id == chat_id:
                    self.current_chat_id = None
                    self._clear_chat_view()
                    self.pages.setCurrentIndex(0)
                    self._assistant_bubble = None
                self._refresh_chat_list()

    def _clear_chat_view(self) -> None:
        self._assistant_bubble = None
        while self.chat_content_layout.count():
            item = self.chat_content_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self.chat_content_layout.addStretch(1)

    def _load_chat(self, chat_id: str) -> None:
        if self._chat_worker and self._chat_worker.isRunning():
            QMessageBox.information(self, "Запрос выполняется", "Остановите генерацию перед переключением диалога.")
            return
        self.current_chat_id = chat_id
        self._assistant_bubble = None
        self._clear_chat_view()
        for message in self.chat_store.get_messages(chat_id):
            if message.role not in {"user", "assistant"}:
                continue
            bubble = MessageBubble(message.role, self.chat_content)
            bubble.set_content(message.content)
            bubble.set_image_path(message.image_path)
            if message.role == "assistant":
                bubble.speak_requested.connect(self._speak)
            self.chat_content_layout.insertWidget(self.chat_content_layout.count() - 1, self._wrap_bubble(bubble, message.role))
        self.pages.setCurrentIndex(1)
        self.input_frame.show()
        if self.app_context is not None:
            self.app_context.mode_router.switch_mode("assistant")
        self._scroll_to_bottom()
        self._refresh_chat_list(select_id=chat_id)

    @staticmethod
    def _wrap_bubble(bubble: MessageBubble, role: str) -> QWidget:
        row = QWidget()
        row.setStyleSheet("background: transparent;")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(6, 5, 6, 5)
        if role == "user":
            layout.addStretch(1)
            layout.addWidget(bubble, 4)
        else:
            layout.addWidget(bubble, 5)
            layout.addStretch(1)
        return row

    def _append_bubble(self, role: str, content: str, image_path: str | None = None) -> MessageBubble:
        bubble = MessageBubble(role, self.chat_content)
        bubble.set_content(content)
        bubble.set_image_path(image_path)
        if role == "assistant":
            bubble.speak_requested.connect(self._speak)
        row = self._wrap_bubble(bubble, role)
        self.chat_content_layout.insertWidget(max(0, self.chat_content_layout.count() - 1), row)
        self._scroll_to_bottom()
        return bubble

    def _scroll_to_bottom(self) -> None:
        QTimer.singleShot(30, lambda: self.chat_scroll.verticalScrollBar().setValue(
            self.chat_scroll.verticalScrollBar().maximum()
        ) if hasattr(self, "chat_scroll") else None)

    def attach_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Прикрепить изображение", str(Path.home()),
            "Изображения (*.png *.jpg *.jpeg *.webp *.bmp)",
        )
        if not path:
            return
        file_path = Path(path)
        try:
            file_size = file_path.stat().st_size
        except OSError as exc:
            QMessageBox.warning(self, "Файл недоступен", str(exc))
            return
        if file_size > 20 * 1024 * 1024:
            QMessageBox.warning(self, "Слишком большой файл", "Максимальный размер изображения — 20 MB.")
            return
        self.pending_image = str(file_path)
        self.attachment_label.setText(f"▧  {file_path.name}")
        self.attachment_label.show()
        self.clear_attachment_button.show()
        self.chat_input.setFocus()

    def _clear_attachment(self) -> None:
        self.pending_image = None
        self.attachment_label.clear()
        self.attachment_label.hide()
        self.clear_attachment_button.hide()

    def _current_system_prompt(self) -> str:
        mode = self.mode_combo.currentData()
        additions = {
            "general": "",
            "coding": " При задачах программирования сначала уточняй среду и версии, объясняй причины ошибок, предлагай поддерживаемый код с обработкой исключений и тестами.",
            "planning": " Для планирования выделяй цель, допущения, этапы, зависимости, риски и проверяемые критерии завершения.",
        }
        return SYSTEM_PROMPT + additions.get(mode, "")

    def _on_mode_changed(self, index: int) -> None:
        label = self.mode_combo.currentText()
        self.statusBar().showMessage(f"AI-режим: {label}", 2500)

    def _on_action_feedback(self, message: str) -> None:
        """Runs on the GUI thread because action_feedback is a Qt signal."""
        text = str(message)[:1800]
        self.statusBar().showMessage(text, 12000)
        self.toast.show_message(text, level="success" if text.lower().startswith(("готово", "открыл", "открываю", "выполнено")) else "info")
        if self.config.voice_output_enabled and not self._close_pending:
            spoken = text[:420]
            if self._tts_worker and self._tts_worker.isRunning():
                self._pending_action_speech.append(spoken)
            else:
                self._speak(spoken)

    def _request_action_confirmation(self, message: str) -> bool:
        """Ask for a destructive action confirmation on the GUI thread."""
        if self._close_pending:
            return False
        completed = threading.Event()
        result: dict[str, bool] = {"confirmed": False}
        try:
            self.confirmation_requested.emit(str(message), (completed, result))
            if not completed.wait(timeout=120.0):
                log.warning("Action confirmation timed out; destructive action denied")
                return False
            return bool(result.get("confirmed", False))
        except Exception:
            log.exception("Could not request action confirmation")
            return False

    def _show_action_confirmation(self, message: str, payload: object) -> None:
        """GUI-thread slot. The payload event releases the waiting action thread."""
        try:
            completed, result = payload  # type: ignore[misc]
            answer = QMessageBox.question(
                self,
                "Подтверждение действия",
                str(message),
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            result["confirmed"] = answer == QMessageBox.Yes
        except Exception:
            log.exception("Confirmation dialog failed")
            try:
                payload[1]["confirmed"] = False  # type: ignore[index]
            except Exception:
                pass
        finally:
            try:
                payload[0].set()  # type: ignore[index]
            except Exception:
                pass

    def send_message(self) -> None:
        if (self._chat_worker and self._chat_worker.isRunning()) or (self._fast_command_worker and self._fast_command_worker.isRunning()):
            return
        text = self.chat_input.toPlainText().strip()
        image_path = self.pending_image
        if not text and image_path:
            text = "Проанализируй прикреплённое изображение и опиши, что на нём изображено."
        if not text:
            return
        model = self._selected_model() or self.config.model

        if not image_path and is_fast_command_candidate(text):
            if not self.current_chat_id:
                self.current_chat_id = self.chat_store.create_chat(model).id
            chat_id = self.current_chat_id
            self.chat_store.add_message(chat_id, "user", text)
            self._append_bubble("user", text)
            self.chat_input.clear()
            self.pages.setCurrentIndex(1)
            self._fast_command_bubble = self._append_bubble("assistant", "Выполняю команду…")
            self._fast_command_bubble.set_streaming(True)
            self._fast_command_chat_id = chat_id
            worker = FastCommandWorker(text, self)
            self._fast_command_worker = worker
            worker.result_ready.connect(lambda result, source=worker: self._on_fast_command_result(source, result))
            worker.finished.connect(lambda source=worker: self._on_fast_command_finished(source))
            worker.finished.connect(worker.deleteLater)
            self._workers.register(worker)
            worker.start()
            self.send_button.setEnabled(False)
            self.voice_button.setEnabled(False)
            self.screen_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.stop_button.setText("■  Остановить")
            self._set_orb_state("executing")
            self.statusBar().showMessage("Выполняю быструю команду в фоновом потоке…")
            return

        try:
            client = OllamaClient(self.config.ollama_url)
        except ValueError as exc:
            QMessageBox.warning(self, "Неверный адрес Ollama", str(exc))
            return
        if model != self.config.model:
            self.config.model = model
            self.config_store.save(self.config)
        if not self.current_chat_id:
            self.current_chat_id = self.chat_store.create_chat(model).id
        self._last_user_prompt = text
        self._last_user_image = image_path
        self.retry_button.setEnabled(True)
        self.chat_store.update_chat_model(self.current_chat_id, model)
        self.chat_store.add_message(self.current_chat_id, "user", text, image_path)
        self._append_bubble("user", text, image_path)
        self.chat_input.clear()
        self._clear_attachment()
        self.pages.setCurrentIndex(1)
        self._refresh_chat_list(select_id=self.current_chat_id)
        records = self.chat_store.get_messages(self.current_chat_id)
        self._assistant_buffer = ""
        self._pending_tokens = ""
        self._request_outcome = ""
        self._assistant_message_id = None
        self._assistant_bubble = self._append_bubble("assistant", "…")
        self._assistant_bubble.set_streaming(True)
        # Apply the same adaptive context/retention policy to the legacy Assistant
        # transport as to the shared learning-mode AI Core. Persisted user settings
        # remain unchanged; only the request is bounded for the active profile.
        policy = self.performance_policy
        if policy is not None:
            effective_num_ctx, effective_keep_alive = effective_ai_settings(self.config, policy)
        else:
            effective_num_ctx, effective_keep_alive = self.config.num_ctx, self.config.keep_alive
        worker = ChatWorker(
            client, model, records, effective_num_ctx,
            self.config.temperature, effective_keep_alive, self,
        )
        worker.system_prompt = self._current_system_prompt()
        self._chat_worker = worker
        worker.chunk_received.connect(self._receive_chunk)
        worker.completed.connect(self._on_generation_completed)
        worker.failed.connect(self._on_generation_failed)
        worker.cancelled.connect(self._on_generation_cancelled)
        worker.finished.connect(lambda w=worker: self._on_chat_thread_finished(w))
        worker.finished.connect(worker.deleteLater)
        self._workers.register(worker)
        worker.start()
        self._flush_timer.start()
        self.stop_button.setEnabled(True)
        self.send_button.setEnabled(False)
        self.voice_button.setEnabled(False)
        self.screen_button.setEnabled(False)
        self._set_orb_state("thinking")
        self.statusBar().showMessage(f"Модель {model} генерирует ответ…")

    def _on_fast_command_result(self, worker: FastCommandWorker, result: str) -> None:
        bubble = self._fast_command_bubble if self._fast_command_worker is worker else None
        chat_id = self._fast_command_chat_id if self._fast_command_worker is worker else None
        if bubble is not None:
            try:
                bubble.set_streaming(False)
                bubble.set_content(result)
            except RuntimeError:
                log.warning("Fast-command message widget was already deleted")
        if chat_id:
            try:
                self.chat_store.add_message(chat_id, "assistant", result)
                self._refresh_chat_list(select_id=self.current_chat_id)
            except Exception:
                log.exception("Could not persist fast-command result")
        if self.config.voice_output_enabled and not self._close_pending:
            self._speak(result)
        self.statusBar().showMessage(result, 7000)

    def _on_fast_command_finished(self, worker: FastCommandWorker) -> None:
        self._workers.discard(worker)
        if self._fast_command_worker is worker:
            self._fast_command_worker = None
            self._fast_command_bubble = None
            self._fast_command_chat_id = None
        if not self._close_pending:
            if not (self._chat_worker and self._chat_worker.isRunning()):
                self.send_button.setEnabled(True)
                self.voice_button.setEnabled(True)
                self.screen_button.setEnabled(True)
            if self._tts_worker and self._tts_worker.isRunning():
                self.stop_button.setText("■  Остановить озвучивание")
                self.stop_button.setEnabled(True)
            else:
                self.stop_button.setText("■  Остановить")
                self.stop_button.setEnabled(False)
            if self._voice_worker and self._voice_worker.isRunning():
                self._set_orb_state("listening")
            elif self._tts_worker and self._tts_worker.isRunning():
                self._set_orb_state("speaking")
            else:
                self._set_orb_state("idle")
        self._retry_close()

    def _receive_chunk(self, chunk: str) -> None:
        self._pending_tokens += chunk

    def _flush_stream_buffer(self) -> None:
        if not self._pending_tokens:
            return
        self._assistant_buffer += self._pending_tokens
        self._pending_tokens = ""
        if self._assistant_bubble:
            self._assistant_bubble.set_content(self._assistant_buffer)
            self._scroll_to_bottom()

    def _persist_assistant_message(self) -> None:
        if not self._assistant_buffer.strip() or not self.current_chat_id:
            return
        try:
            self.chat_store.add_message(self.current_chat_id, "assistant", self._assistant_buffer)
            self._refresh_chat_list(select_id=self.current_chat_id)
        except Exception:
            log.exception("Could not persist assistant response")

    def _on_generation_completed(self) -> None:
        self._flush_stream_buffer()
        if not self._assistant_buffer.strip():
            self._assistant_buffer = "Модель завершила запрос, но не вернула текстовый ответ. Проверьте логи Ollama и параметры модели."
        else:
            self._assistant_buffer = parse_and_execute_ai_actions(
                self._assistant_buffer,
                on_result=self.action_feedback.emit,
                confirmation_callback=self._request_action_confirmation,
            )
        if self._assistant_bubble:
            self._assistant_bubble.set_content(self._assistant_buffer)
        self._persist_assistant_message()
        self._request_outcome = "completed"
        if self.config.voice_output_enabled:
            self._speak(self._assistant_buffer)
        self._set_orb_state("speaking" if self.config.voice_output_enabled else "idle")
        self.statusBar().showMessage("Ответ получен и сохранён локально", 5000)

    def _on_generation_failed(self, message: str) -> None:
        self._flush_stream_buffer()
        if self._assistant_buffer:
            self._assistant_buffer += f"\n\nОшибка запроса: {message}"
        else:
            self._assistant_buffer = f"Не удалось получить ответ от Ollama.\n\n{message}"
        if self._assistant_bubble:
            self._assistant_bubble.set_content(self._assistant_buffer)
        self._persist_assistant_message()
        self._request_outcome = "failed"
        self._set_orb_state("error")
        self.statusBar().showMessage("Ошибка AI-запроса · подробности в журнале приложения", 8000)
        self.toast.show_message(str(message), level="error", duration=6500)

    def _on_generation_cancelled(self) -> None:
        self._flush_stream_buffer()
        if self._assistant_buffer.strip():
            self._assistant_buffer += "\n\nГенерация остановлена пользователем."
        if self._assistant_bubble:
            if not self._assistant_buffer.strip():
                self._assistant_buffer = "Генерация остановлена."
            self._assistant_bubble.set_content(self._assistant_buffer)
            self._persist_assistant_message()
        self._request_outcome = "cancelled"
        self._set_orb_state("idle")
        self.statusBar().showMessage("Генерация отменена", 3000)

    def stop_generation(self) -> None:
        stopped_any = False
        if self._chat_worker and self._chat_worker.isRunning():
            self._chat_worker.stop()
            stopped_any = True
        if self._tts_worker and self._tts_worker.isRunning():
            self._tts_worker.stop()
            stopped_any = True
        if self.english_workspace is not None:
            player = getattr(self.english_workspace, "_playback_worker", None)
            if player is not None and player.isRunning():
                player.stop()
                stopped_any = True
        if self._fast_command_worker and self._fast_command_worker.isRunning():
            self._fast_command_worker.stop()
            stopped_any = True
            self.toast.show_message(
                "Отмена запрошена. Уже выполняющийся вызов браузера/Windows может завершиться только на безопасной границе.",
                level="warning", duration=5500,
            )
        if stopped_any:
            self.stop_button.setEnabled(False)
            self.statusBar().showMessage("Отправлен запрос на остановку активных задач…", 3000)

    def _on_chat_thread_finished(self, worker: ChatWorker) -> None:
        self._workers.discard(worker)
        if self._chat_worker is worker:
            self._chat_worker = None
        self._flush_timer.stop()
        if self._assistant_bubble:
            self._assistant_bubble.set_streaming(False)
        self.send_button.setEnabled(True)
        self.voice_button.setEnabled(True)
        self.screen_button.setEnabled(True)
        if self._tts_worker and self._tts_worker.isRunning():
            self.stop_button.setText("■  Остановить озвучивание")
            self.stop_button.setEnabled(True)
        else:
            self.stop_button.setText("■  Остановить")
            self.stop_button.setEnabled(False)
        if self._request_outcome == "failed":
            self._set_orb_state("error")
        elif self._tts_worker and self._tts_worker.isRunning():
            self._set_orb_state("speaking")
        elif self._voice_worker and self._voice_worker.isRunning():
            self._set_orb_state("listening")
        else:
            self._set_orb_state("idle")
        self.chat_input.setFocus()

    def _start_connection_check(self) -> None:
        if self._connection_worker and self._connection_worker.isRunning():
            self._connection_check_pending = True
            return
        worker = ConnectionWorker(self.config.ollama_url, self)
        self._connection_worker = worker
        worker.result_ready.connect(
            lambda online, message, models, source=worker: self._on_connection_result_for_worker(
                source, online, message, models
            )
        )
        worker.finished.connect(lambda w=worker: self._on_connection_finished(w))
        worker.finished.connect(worker.deleteLater)
        self._workers.register(worker)
        worker.start()

    def _on_connection_result_for_worker(
        self, worker: ConnectionWorker, online: bool, message: str, models: list[str]
    ) -> None:
        if worker.base_url != self.config.ollama_url:
            return
        self._on_connection_result(online, message, models)

    def _on_connection_result(self, online: bool, message: str, models: list[str]) -> None:
        if online:
            self.ollama_status.setText("● Ollama Online")
            self.ollama_status.setStyleSheet("color: #7FD9B1; font-size: 11px; padding: 0 5px;")
            current = self.model_combo.currentText().strip() or self.config.model
            self.model_combo.blockSignals(True)
            self.model_combo.clear()
            self.model_combo.addItems(models)
            if current not in models:
                self.model_combo.addItem(current + "  · не найден")
                self.model_combo.setCurrentIndex(self.model_combo.count() - 1)
            else:
                self.model_combo.setCurrentText(current)
            self.model_combo.blockSignals(False)
            self.statusBar().showMessage(f"Ollama доступна · найдено моделей: {len(models)}", 5000)
        else:
            self.ollama_status.setText("○ Ollama Offline")
            self.ollama_status.setStyleSheet("color: #E4A1AE; font-size: 11px; padding: 0 5px;")
            self.statusBar().showMessage(message, 10000)

    def _on_connection_finished(self, worker: ConnectionWorker) -> None:
        self._workers.discard(worker)
        if self._connection_worker is worker:
            self._connection_worker = None
        if self._connection_check_pending and not self._close_pending:
            self._connection_check_pending = False
            self._start_connection_check()

    def _selected_model(self) -> str:
        return self.model_combo.currentText().strip().replace("  · не найден", "")

    def _select_model(self, model: str) -> None:
        model = model.strip().replace("  · не найден", "")
        if not model:
            return
        self.config.model = model
        self.config_store.save(self.config)
        self._sync_ai_core_settings()
        if self.current_chat_id:
            self.chat_store.update_chat_model(self.current_chat_id, model)
        self.statusBar().showMessage(f"Выбрана локальная модель: {model}", 3500)

    def open_settings(self) -> None:
        if self._settings_dialog is not None:
            try:
                if self._settings_dialog.isVisible():
                    self._settings_dialog.raise_()
                    self._settings_dialog.activateWindow()
                    return
            except RuntimeError:
                self._settings_dialog = None
        dialog = SettingsDialog(self.config, self)
        self._settings_dialog = dialog
        dialog.settings_saved.connect(self._apply_settings)
        try:
            dialog.exec_()
        finally:
            if self._settings_dialog is dialog:
                self._settings_dialog = None

    def _apply_settings(self, config: AppConfig) -> None:
        try:
            configure_browser(config.browser_profile_dir, config.browser_executable_path)
        except Exception as exc:
            log.exception("Browser preferences could not be applied")
            QMessageBox.warning(self, "Настройки браузера", str(exc))
            return
        self.config = config
        if self.app_context is not None:
            self.app_context.config = config
            # Refresh the file-based English recognizer as well as the live-mic
            # worker. Otherwise a newly selected model would require an app restart.
            from ..voice.providers import VoskFileTranscriber
            self.app_context.english.pronunciation.recognizer = (
                VoskFileTranscriber(config.english_voice_model_path)
                if config.english_voice_model_path else None
            )
        self.config_store.save(config)
        self._apply_performance_profile()
        self.model_combo.blockSignals(True)
        self.model_combo.clear()
        self.model_combo.addItem(config.model)
        self.model_combo.setCurrentText(config.model)
        self.model_combo.blockSignals(False)
        self._start_connection_check()
        self.statusBar().showMessage("Настройки сохранены в локальном профиле", 4000)

    def open_neuroos(self) -> None:
        if self._neuroos_dialog and self._neuroos_dialog.isVisible():
            self._neuroos_dialog.raise_(); self._neuroos_dialog.activateWindow(); return
        registry = self.app_context.tool_registry if self.app_context is not None else None
        self._neuroos_dialog = NeuroOSDialog(self, tool_registry=registry)
        self._neuroos_dialog.show()

    def open_tools(self) -> None:
        if self._tools_dialog and self._tools_dialog.isVisible():
            self._tools_dialog.raise_()
            self._tools_dialog.activateWindow()
            return
        policy = self.performance_policy
        self._tools_dialog = ToolsDialog(
            self.config.camera_index, self, self.config.camera_url,
            camera_fps=policy.camera_fps if policy else 15,
            camera_width=policy.camera_width if policy else 640,
            camera_height=policy.camera_height if policy else 480,
            monitor_interval=policy.monitor_interval_seconds if policy else 2.5,
        )
        self._tools_dialog.closed_ready.connect(self._on_tools_dialog_closed)
        self._tools_dialog.camera_status_changed.connect(self._on_camera_status)
        self._tools_dialog.show()

    def open_camera_tools(self) -> None:
        self.open_tools()
        if self._tools_dialog is not None:
            self._tools_dialog.tabs.setCurrentIndex(1)

    def _on_camera_status(self, message: str) -> None:
        text = str(message)
        lower = text.lower()
        active = any(token in lower for token in ("камера активна", "камера подключается", "распознан жест", "камера останавливается"))
        gesture_active = "жест" in lower and active
        gesture_detected = "распознан жест" in lower
        if "камера остановлена" in lower or "не удалось открыть камеру" in lower:
            active = False
            gesture_active = False
        self.camera_indicator.setText("CAMERA · ON" if active else "CAMERA · OFF")
        self.camera_indicator.setStyleSheet(
            "color:#83DDB7;font-size:10px;font-weight:700;" if active else "color:#9095AD;font-size:10px;"
        )
        mode = self.app_context.state.snapshot().mode.value if self.app_context else "assistant"
        if self.app_context is not None:
            event_name = "camera.active" if active else "camera.status"
            self.app_context.events.publish(event_name, {"status": text[:180]}, mode)
            self.app_context.state.set_flag("CAMERA_ACTIVE", active)
            self.app_context.state.set_flag("GESTURE_ACTIVE", gesture_active)
            # Camera activity is an independent flag; do not overwrite the
            # current voice/learning status while mic capture or TTS is active.
        if gesture_detected and self.app_context is not None:
            self.app_context.events.publish("gesture.detected", {"label": text[:120]}, mode)

    def _active_mode(self) -> str:
        if self.app_context is not None:
            return self.app_context.state.snapshot().mode.value
        return "assistant"

    def _set_voice_status(self, label: str, state: str) -> None:
        self.voice_state_label.setText(str(label)[:70])
        self.voice_state_label.setToolTip(str(label))
        if self.app_context is not None:
            self.app_context.state.set_activity(status=state)
            for flag in ("LISTENING", "PROCESSING", "SPEAKING", "ERROR", "IDLE"):
                self.app_context.state.set_flag(flag, flag == state)
            mode = self.app_context.state.snapshot().mode.value
            self.app_context.events.publish(
                f"voice.state.{state.lower()}", {"status": str(label)[:160]}, mode
            )

    def toggle_voice_input(self) -> None:
        if self._voice_worker and self._voice_worker.isRunning():
            self._voice_worker.stop()
            self.global_voice_button.setText("🎙 Микрофон")
            self.voice_button.setText("◉  Голос")
            self._set_voice_status("Микрофон останавливается…", "IDLE")
            return
        active_mode = self._active_mode()
        if active_mode == "english":
            model_path = self.config.english_voice_model_path.strip()
            language_label = "English Vosk"
        else:
            model_path = self.config.voice_model_path.strip()
            language_label = "Русский Vosk"
        if not model_path or not Path(model_path).is_dir():
            title = "Нужна английская модель Vosk" if active_mode == "english" else "Нужна локальная модель Vosk"
            detail = (
                "Для English Mode выберите локальную английскую Vosk-модель в настройках."
                if active_mode == "english" else
                "Для Assistant и Programming Mode выберите русскую Vosk-модель в настройках."
            )
            QMessageBox.information(self, title, detail)
            self.open_settings()
            return
        if self._tts_worker and self._tts_worker.isRunning():
            self._tts_worker.stop()
        worker = SpeechRecognitionWorker(model_path, self, self.config.voice_input_device)
        self._voice_worker = worker
        worker.transcript_ready.connect(self._route_voice_transcript)
        worker.failed.connect(self._voice_failed)
        worker.status_changed.connect(self._on_voice_worker_status)
        worker.finished.connect(lambda w=worker: self._voice_thread_finished(w))
        worker.finished.connect(worker.deleteLater)
        self._workers.register(worker)
        worker.start()
        self.global_voice_button.setText("■ Стоп")
        self.voice_button.setText("■  Стоп микрофон")
        self._set_voice_status(f"Подключение · {language_label}", "LISTENING")
        self._set_orb_state("listening")

    def _on_voice_worker_status(self, message: str) -> None:
        self.statusBar().showMessage(str(message), 3500)
        if "Слушаю" in str(message):
            self._set_voice_status(str(message), "LISTENING")
        elif "остановлен" in str(message).lower():
            self._set_voice_status("Голос · ожидание", "IDLE")

    def _route_voice_transcript(self, text: str) -> None:
        transcript = str(text).strip()
        if not transcript or time.monotonic() < self._echo_blocked_until:
            return
        active_mode = self._active_mode()
        self._set_voice_status(f"Распознано: {transcript[:48]}", "PROCESSING")
        if self.app_context is not None:
            self.app_context.events.publish(
                "voice.transcript.final", {"text": transcript[:2000], "language": "en" if active_mode == "english" else "ru"},
                active_mode,
            )
        if self.config.pause_browser_video_for_voice_questions:
            try:
                from ..system.actions import pause_managed_browser_video
                pause_worker = ServiceWorker(pause_managed_browser_video, self)
                pause_worker.succeeded.connect(
                    lambda paused, value=transcript: self._after_optional_video_pause(value, bool(paused))
                )
                pause_worker.failed.connect(lambda _error, value=transcript: self._dispatch_voice_transcript(value))
                pause_worker.finished.connect(pause_worker.deleteLater)
                self._workers.register(pause_worker)
                pause_worker.start()
                return
            except Exception:
                log.exception("Optional managed-video pause failed")
        self._dispatch_voice_transcript(transcript)

    def _after_optional_video_pause(self, transcript: str, paused: bool) -> None:
        if paused:
            self._video_resume_available = True
            self.resume_video_button.setEnabled(True)
            self._workspace_notify("Видео в управляемом браузере поставлено на паузу для вопроса.", "info")
            if self.app_context is not None:
                self.app_context.events.publish("video.paused_for_voice_question", {}, self._active_mode())
        self._dispatch_voice_transcript(transcript)

    def _dispatch_voice_transcript(self, transcript: str) -> None:
        mode = self._active_mode()
        if mode == "assistant":
            self._set_voice_status(f"Субтитры: {transcript[:48]}", "LISTENING")
            self._insert_transcript(transcript)
            return
        if self.app_context is None:
            self._workspace_notify("Backend-контекст недоступен.", "error")
            self._set_voice_status("Голос · ошибка", "ERROR")
            return
        if mode == "programming":
            self._set_voice_status("Programming Mentor · обрабатываю вопрос", "PROCESSING")
            request = ModeRequest(
                AppMode.PROGRAMMING,
                [{"role": "user", "content": transcript}],
                context={"source": "voice", "learning_progress": self.app_context.programming.get_progress()},
            )
            self._voice_route_worker = ServiceWorker(
                lambda: self.app_context.mode_router.handle(request), self,
                cancel_callback=self.app_context.ai_core.cancel,
            )
            worker = self._voice_route_worker
            worker.succeeded.connect(lambda answer, question=transcript: self._show_programming_voice_answer(question, str(answer)))
            worker.failed.connect(lambda error: self._voice_route_failed(error))
            worker.finished.connect(lambda w=worker: self._voice_route_finished(w))
            self._workers.register(worker)
            worker.start()
            return
        if mode == "english":
            self._set_voice_status("English Tutor · принимаю реплику", "PROCESSING")
            if self.english_workspace is not None:
                self.english_workspace.submit_voice_text(transcript)
            else:
                self._voice_route_failed("English Workspace недоступен")
            return
        self._voice_route_failed(f"Неизвестный режим: {mode}")

    def _show_programming_voice_answer(self, question: str, answer: str) -> None:
        if self.programming_workspace is not None:
            self.programming_workspace.show_voice_exchange(question, answer)
        self._set_voice_status("Programming Mentor · ответ готов", "IDLE")
        if self.config.voice_output_enabled and not self._close_pending:
            self._speak(answer)

    def _voice_route_failed(self, error: str) -> None:
        self._set_voice_status("Голос · ошибка обработки", "ERROR")
        self._workspace_notify(f"Не удалось обработать голосовой запрос: {error}", "error")

    def _voice_route_finished(self, worker: ServiceWorker) -> None:
        self._workers.discard(worker)
        if self._voice_route_worker is worker:
            self._voice_route_worker = None

    def _on_english_voice_turn_finished(self, success: bool, message: str) -> None:
        player = getattr(self.english_workspace, "_playback_worker", None) if self.english_workspace else None
        speaking = bool(player and player.isRunning())
        self._set_voice_status(
            "English Tutor · говорит" if speaking else ("English Tutor · ответ готов" if success else "English Tutor · ошибка"),
            "SPEAKING" if speaking else ("IDLE" if success else "ERROR"),
        )
        if message:
            self.voice_state_label.setToolTip(message[:500])

    def _on_english_speech_started(self) -> None:
        # Prevent speaker output from being transcribed back into the active mic.
        self._echo_blocked_until = float("inf")
        self._set_voice_status("English Tutor · синтез речи", "SPEAKING")

    def _on_english_speech_finished(self) -> None:
        self._echo_blocked_until = time.monotonic() + 0.5
        if self._voice_worker and self._voice_worker.isRunning():
            self._set_voice_status("English · слушаю", "LISTENING")
        else:
            self._set_voice_status("Голос · ожидание", "IDLE")

    def resume_managed_video(self) -> None:
        if not self._video_resume_available:
            return
        from ..system.actions import resume_managed_browser_video
        worker = ServiceWorker(resume_managed_browser_video, self)
        worker.succeeded.connect(self._on_managed_video_resumed)
        worker.failed.connect(lambda error: self._workspace_notify(f"Не удалось продолжить видео: {error}", "error"))
        worker.finished.connect(worker.deleteLater)
        self._workers.register(worker)
        worker.start()

    def _on_managed_video_resumed(self, resumed: bool) -> None:
        if resumed:
            self._video_resume_available = False
            self.resume_video_button.setEnabled(False)
            self._workspace_notify("Воспроизведение в управляемом браузере продолжено.", "success")
            if self.app_context is not None:
                self.app_context.events.publish("video.resumed_by_user", {}, self._active_mode())
        else:
            self._workspace_notify("В управляемом браузере не найден поддерживаемый активный видеоплеер.", "warning")

    def stop_voice_io(self) -> None:
        stopped = False
        if self._voice_worker and self._voice_worker.isRunning():
            self._voice_worker.stop()
            stopped = True
        if self._voice_route_worker and self._voice_route_worker.isRunning():
            self._voice_route_worker.stop()
            stopped = True
        if self.english_workspace is not None:
            mode_worker = getattr(self.english_workspace, "_worker", None)
            if mode_worker is not None and mode_worker.isRunning():
                mode_worker.stop()
                stopped = True
        if self._tts_worker and self._tts_worker.isRunning():
            self._tts_worker.stop()
            stopped = True
        if self.english_workspace is not None:
            player = getattr(self.english_workspace, "_playback_worker", None)
            if player is not None and player.isRunning():
                player.stop()
                stopped = True
        self.global_voice_button.setText("🎙 Микрофон")
        self._set_voice_status("Голос останавливается…" if stopped else "Голос · ожидание", "IDLE")
        if stopped:
            self.statusBar().showMessage("Запрошена остановка голосовой подсистемы…", 2500)

    def _insert_transcript(self, text: str) -> None:
        # АНТИЭХО: пока Silero говорит (или 0.5 сек после) — игнорируем микрофон Vosk
        if time.monotonic() < self._echo_blocked_until:
            return
        current = self.chat_input.toPlainText().strip()
        combined = f"{current} {text}".strip() if current else text
        self.chat_input.setPlainText(combined)
        self.chat_input.setFocus()
        if self.auto_voice_button.isChecked() and not (self._chat_worker and self._chat_worker.isRunning()):
            self.send_message()

    def _voice_failed(self, message: str) -> None:
        self._set_voice_status("Голос · ошибка микрофона", "ERROR")
        self.statusBar().showMessage("Голосовой ввод недоступен", 5000)
        self.toast.show_message(message, level="error", duration=6500)

    def _voice_thread_finished(self, worker: SpeechRecognitionWorker) -> None:
        self._workers.discard(worker)
        if self._voice_worker is worker:
            self._voice_worker = None
        self.voice_button.setText("◉  Голос")
        self.global_voice_button.setText("🎙 Микрофон")
        if self._tts_worker and self._tts_worker.isRunning():
            self._set_orb_state("speaking")
        elif not (self._chat_worker and self._chat_worker.isRunning()):
            self._set_orb_state("idle")

    def _speak(self, text: str) -> None:
        if self._close_pending or not str(text).strip():
            return
        if self._tts_worker and self._tts_worker.isRunning():
            self._pending_action_speech.append(str(text)[:2500])
            return
        # АНТИЭХО: блокируем приём с микрофона на весь период озвучки
        self._echo_blocked_until = float("inf")
        worker = TextToSpeechWorker(
            text[:2500], self, speaker=self.config.voice_speaker, volume=self.config.voice_volume
        )
        self._tts_worker = worker
        worker.failed.connect(lambda message: (self.statusBar().showMessage(message, 6000), self.toast.show_message(message, level="error", duration=6500)))
        worker.finished.connect(lambda w=worker: self._tts_thread_finished(w))
        worker.finished.connect(worker.deleteLater)
        self._workers.register(worker)
        worker.start()
        self.stop_button.setText("■  Остановить озвучивание")
        self.stop_button.setEnabled(True)
        self._set_orb_state("speaking")

    def _tts_thread_finished(self, worker: TextToSpeechWorker) -> None:
        self._workers.discard(worker)
        if self._tts_worker is worker:
            self._tts_worker = None
            # АНТИЭХО: разблокируем микрофон через 0.5 сек после окончания озвучки
            self._echo_blocked_until = time.monotonic() + 0.5
        if not (self._chat_worker and self._chat_worker.isRunning()):
            self.stop_button.setText("■  Остановить")
            self.stop_button.setEnabled(False)
        if self._voice_worker and self._voice_worker.isRunning():
            self._set_orb_state("listening")
        elif not (self._chat_worker and self._chat_worker.isRunning()):
            self._set_orb_state("idle")
        if self._pending_action_speech and self.config.voice_output_enabled and not self._close_pending:
            next_message = self._pending_action_speech.pop(0)
            QTimer.singleShot(120, lambda value=next_message: self._speak(value))

    def _update_status_metrics(self, data) -> None:
        self.cpu_status.setText(f"CPU {data.cpu_percent:.0f}%")
        self.ram_status.setText(f"RAM {data.ram_used_gb:.1f}/{data.ram_total_gb:.1f} GB")
        self.gpu_status.setText(f"GPU* {data.gpu_percent:.0f}%" if data.gpu_percent is not None else "GPU —")
        self.gpu_status.setToolTip("* Максимум по доступным Windows GPU-engine counters; это не суммарная загрузка всего адаптера.")

    def _on_tools_dialog_closed(self) -> None:
        self._tools_dialog = None
        self._retry_close()

    def _owned_workers(self):
        workers = [
            self._chat_worker, self._fast_command_worker, self._voice_worker,
            self._monitor_worker, self._tts_worker, self._connection_worker,
            self._voice_route_worker,
        ]
        if self.programming_workspace is not None:
            workers.append(getattr(self.programming_workspace, "_worker", None))
        if self.english_workspace is not None:
            workers.append(getattr(self.english_workspace, "_worker", None))
            workers.append(getattr(self.english_workspace, "_playback_worker", None))
        unique = []
        seen = set()
        for worker in workers:
            if worker is not None and id(worker) not in seen:
                seen.add(id(worker))
                unique.append(worker)
        return tuple(unique)

    def _retry_close(self) -> None:
        if self._close_pending and not self._close_retry_scheduled:
            self._close_retry_scheduled = True
            QTimer.singleShot(150, self._perform_close_retry)

    def _perform_close_retry(self) -> None:
        self._close_retry_scheduled = False
        if not self._close_pending or not self.isVisible():
            return
        workers = self._owned_workers()
        active = any(worker.isRunning() for worker in workers) or bool(active_action_plan_threads())
        tools_open = bool(self._tools_dialog and self._tools_dialog.isVisible())
        neuroos_open = bool(self._neuroos_dialog and self._neuroos_dialog.isVisible())
        if active or tools_open or neuroos_open:
            self._retry_close()
        else:
            self.close()

    def closeEvent(self, event) -> None:
        self._close_pending = True
        cancel_action_plans()
        workers = self._owned_workers()
        for worker in workers:
            if worker.isRunning():
                try:
                    stop = getattr(worker, "stop", None)
                    if callable(stop):
                        stop()
                    else:
                        worker.requestInterruption()
                except Exception:
                    log.exception("Worker stop request failed")
        tools_dialog = self._tools_dialog
        neuroos_dialog = self._neuroos_dialog
        if is_widget_visible(tools_dialog):
            tools_dialog.close()
        if is_widget_visible(neuroos_dialog):
            neuroos_dialog.close()
        if is_widget_visible(tools_dialog) or is_widget_visible(neuroos_dialog):
            self._retry_close()
            event.ignore()
            return
        active_action_plans = active_action_plan_threads()
        active = [worker for worker in workers if worker.isRunning()]
        if active or active_action_plans:
            for worker in active:
                identity = id(worker)
                if identity not in self._close_waiting_ids:
                    self._close_waiting_ids.add(identity)
                    worker.finished.connect(self._retry_close)
            self.statusBar().showMessage(
                "Завершаю фоновые задачи и отменяю план действий. Окно закроется после освобождения ресурсов…"
            )
            self._retry_close()
            event.ignore()
            return
        remaining = self._workers.shutdown(50)
        if remaining:
            self.statusBar().showMessage("Ожидание остановки: " + ", ".join(remaining))
            event.ignore()
            return
        self._close_pending = False
        try:
            if self.app_context is not None:
                failures = self.app_context.close()
                if failures:
                    log.warning("Application resources did not shut down cleanly: %s", failures)
            else:
                self.chat_store.close()
        except Exception:
            log.exception("Could not close application services / SQLite connection")
        event.accept()

    def _sync_ai_core_settings(self) -> None:
        """Keep the shared AI Core aligned with settings changed in the legacy UI."""
        if self.app_context is None:
            return
        try:
            from neurojarvis.ai.core import AISettings
            policy = self.performance_policy
            if policy is not None:
                num_ctx, keep_alive = effective_ai_settings(self.config, policy)
            else:
                num_ctx, keep_alive = self.config.num_ctx, self.config.keep_alive
            self.app_context.ai_core.update_settings(AISettings(
                model=self.config.model, num_ctx=num_ctx,
                temperature=self.config.temperature, keep_alive=keep_alive,
            ))
        except Exception:
            log.exception("Could not update shared AI Core settings")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if hasattr(self, "toast") and self.toast.isVisible():
            self.toast.move(max(12, self.width() - self.toast.width() - 24), 22)

    def _apply_dark_titlebar(self) -> None:
        try:
            import ctypes
            hwnd = int(self.winId())
            dwmapi = ctypes.windll.dwmapi
            dark = ctypes.c_int(1)
            dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
            color = ctypes.c_int(0x00140B08)
            dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(color), ctypes.sizeof(color))
        except Exception:
            pass