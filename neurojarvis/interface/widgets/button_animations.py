"""Subtle, low-cost hover/press feedback for every QPushButton in the app."""
from __future__ import annotations

from PyQt5.QtCore import QEasingCurve, QEvent, QObject, QPropertyAnimation
from PyQt5.QtWidgets import QApplication, QGraphicsOpacityEffect, QPushButton


class ButtonHoverAnimator(QObject):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._animations: dict[int, QPropertyAnimation] = {}
        self.enabled = True

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        if not self.enabled:
            for animation in self._animations.values():
                animation.stop()

    def eventFilter(self, watched, event):
        if not self.enabled:
            return False
        if not isinstance(watched, QPushButton):
            return False
        event_type = event.type()
        target = None
        if event_type == QEvent.Enter:
            target = 1.0
        elif event_type == QEvent.Leave:
            target = 0.965
        elif event_type == QEvent.MouseButtonPress:
            target = 0.92
        elif event_type == QEvent.MouseButtonRelease:
            target = 1.0 if watched.underMouse() else 0.965
        if target is None:
            return False

        effect = getattr(watched, "_neurojarvis_opacity_effect", None)
        if effect is None:
            # Keep any effect explicitly installed by a widget's own design.
            if watched.graphicsEffect() is not None:
                return False
            effect = QGraphicsOpacityEffect(watched)
            effect.setOpacity(0.965)
            watched.setGraphicsEffect(effect)
            watched._neurojarvis_opacity_effect = effect

        key = id(watched)
        animation = self._animations.get(key)
        if animation is None:
            animation = QPropertyAnimation(effect, b"opacity", self)
            animation.setDuration(115)
            animation.setEasingCurve(QEasingCurve.OutCubic)
            self._animations[key] = animation
            watched.destroyed.connect(lambda _=None, item_key=key: self._animations.pop(item_key, None))
        animation.stop()
        animation.setStartValue(effect.opacity())
        animation.setEndValue(target)
        animation.start()
        return False


def install_button_animations(parent=None) -> ButtonHoverAnimator | None:
    app = QApplication.instance()
    if app is None:
        return None
    animator = ButtonHoverAnimator(parent)
    app.installEventFilter(animator)
    return animator
