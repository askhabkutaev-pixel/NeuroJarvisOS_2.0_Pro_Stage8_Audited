from __future__ import annotations

from PyQt5.QtCore import QEasingCurve, QPropertyAnimation, Qt, QTimer, pyqtSignal
from PyQt5.QtWidgets import QApplication, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from .markdown_view import MarkdownView


class MessageBubble(QFrame):
    speak_requested = pyqtSignal(str)

    def __init__(self, role: str, parent=None) -> None:
        super().__init__(parent)
        self.role = role
        self.setObjectName("MessageBubble")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumWidth(340)
        self.setMaximumWidth(860)
        self._apply_card_style(streaming=False)
        self._fade_effect = QGraphicsOpacityEffect(self)
        self._fade_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._fade_effect)
        self._fade_animation = QPropertyAnimation(self._fade_effect, b"opacity", self)
        self._fade_animation.setDuration(190)
        self._fade_animation.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_animation.setStartValue(0.0)
        self._fade_animation.setEndValue(1.0)
        self._fade_animation.start()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 12, 16, 12)
        outer.setSpacing(6)

        head = QHBoxLayout()
        head.setSpacing(6)
        self.author = QLabel("◈  NEUROJARVIS" if role == "assistant" else "ВЫ")
        self.author.setStyleSheet(
            "color: #B49AFF; font-size: 10px; font-weight: 700; letter-spacing: 1px; border: 0; background: transparent;"
            if role == "assistant" else
            "color: #D2B8FF; font-size: 10px; font-weight: 700; letter-spacing: 1px; border: 0; background: transparent;"
        )
        head.addWidget(self.author)
        head.addStretch(1)

        if role == "assistant":
            self.speak_button = QPushButton("🔊 Озвучить")
            self.speak_button.setObjectName("Ghost")
            self.speak_button.setMaximumHeight(25)
            self.speak_button.setStyleSheet("font-size: 10px; padding: 3px 9px;")
            self.speak_button.clicked.connect(lambda: self.speak_requested.emit(self._source))
            head.addWidget(self.speak_button)
        else:
            self.speak_button = None

        self.copy_button = QPushButton("Копировать")
        self.copy_button.setObjectName("Ghost")
        self.copy_button.setMaximumHeight(25)
        self.copy_button.setStyleSheet("font-size: 10px; padding: 3px 9px;")
        self.copy_button.clicked.connect(self.copy_content)
        head.addWidget(self.copy_button)
        outer.addLayout(head)

        self.image_label = QLabel()
        self.image_label.setStyleSheet("color: #9BA1BD; font-size: 10px; border: 0; background: transparent;")
        self.image_label.hide()
        outer.addWidget(self.image_label)

        self.view = MarkdownView(self)
        outer.addWidget(self.view)
        self._source = ""
        self._streaming = False

    def _apply_card_style(self, streaming: bool) -> None:
        if self.role == "assistant":
            border = "#8C65E8" if streaming else "#353C5C"
            self.setStyleSheet(
                f"QFrame#MessageBubble {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #161A2B, stop:1 #1C2136); border: 1px solid {border}; border-radius: 16px; }}"
            )
        else:
            self.setStyleSheet(
                "QFrame#MessageBubble { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #26203B, stop:1 #31264D); border: 1px solid #584380; border-radius: 16px; }"
            )

    def set_content(self, text: str) -> None:
        self._source = text
        if self._streaming:
            self.view.setPlainText(text + " ▍")
            self.view._adjust_height()
        else:
            self.view.set_markdown(text)

    def set_image_path(self, path: str | None) -> None:
        if path:
            from pathlib import Path
            self.image_label.setText(f"▧  Вложение: {Path(path).name}")
            self.image_label.show()

    def copy_content(self) -> None:
        QApplication.clipboard().setText(self._source)
        self.copy_button.setText("✓ Скопировано")
        self.copy_button.setStyleSheet(
            "font-size: 10px; padding: 3px 9px; color: #80FFB8; border: 1px solid #3E8E63; background: #183326;"
        )
        QTimer.singleShot(1500, self._reset_copy_button)

    def _reset_copy_button(self) -> None:
        try:
            self.copy_button.setText("Копировать")
            self.copy_button.setStyleSheet("font-size: 10px; padding: 3px 9px;")
        except RuntimeError:
            pass

    def set_streaming(self, active: bool) -> None:
        was_streaming = self._streaming
        self._streaming = active
        self._apply_card_style(active)
        self.copy_button.setEnabled(not active)
        if self.speak_button is not None:
            self.speak_button.setEnabled(not active)
        if was_streaming and not active:
            self.view.set_markdown(self._source)


def add_message_row(container_layout: QVBoxLayout, bubble: MessageBubble, role: str) -> None:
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
    container_layout.addWidget(row)
