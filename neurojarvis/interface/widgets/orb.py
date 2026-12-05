from __future__ import annotations

import math

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QPainter, QRadialGradient, QPen
from PyQt5.QtWidgets import QWidget


class AIOrb(QWidget):
    PALETTE = {
        "idle": (QColor("#A78BFA"), QColor("#4C5DAA"), QColor("#C4B5FD")),
        "listening": (QColor("#68D7FF"), QColor("#276DA8"), QColor("#B3EEFF")),
        "thinking": (QColor("#B38BFF"), QColor("#6044A8"), QColor("#E3C8FF")),
        "speaking": (QColor("#8CEBFF"), QColor("#3F71C8"), QColor("#D0FAFF")),
        "executing": (QColor("#65E6C8"), QColor("#236B76"), QColor("#C7FFF4")),
        "error": (QColor("#FF8BA7"), QColor("#8A3457"), QColor("#FFD1DC")),
        "recognizing": (QColor("#74E0D0"), QColor("#246D78"), QColor("#C9FFF4")),
        "synthesizing": (QColor("#9CC8FF"), QColor("#365D9A"), QColor("#E0F0FF")),
        "disabled": (QColor("#687087"), QColor("#30384A"), QColor("#A9B2C7")),
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(118, 118)
        self.setMaximumSize(156, 156)
        self.state = "idle"
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance)
        self._reduced_motion = False
        self._animation_fps = 15
        self._timer.setInterval(1000 // self._animation_fps)

    def set_performance_fps(self, fps: int) -> None:
        """Set a bounded repaint rate selected by the adaptive performance policy."""
        self._animation_fps = max(5, min(30, int(fps)))
        self._timer.setInterval(max(33, 1000 // self._animation_fps))

    def set_state(self, state: str) -> None:
        state = state.lower()
        if state not in self.PALETTE:
            state = "idle"
        self.state = state
        if self._reduced_motion or self.state == "disabled":
            self._timer.stop()
        elif self.isVisible() and not self._timer.isActive():
            self._timer.start()
        self.update()

    def set_reduced_motion(self, enabled: bool) -> None:
        self._reduced_motion = bool(enabled)
        if self._reduced_motion:
            self._timer.stop()
        elif self.isVisible() and self.state != "disabled":
            self._timer.start()
        self.update()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._reduced_motion and self.state != "disabled":
            self._timer.start()

    def hideEvent(self, event) -> None:
        self._timer.stop()
        super().hideEvent(event)

    def _advance(self) -> None:
        speed = 0.035 if self.state == "idle" else (0.10 if self.state == "executing" else 0.075)
        self._phase = (self._phase + speed) % (math.pi * 2)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        side = min(self.width(), self.height())
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = side * 0.36
        primary, secondary, highlight = self.PALETTE[self.state]

        glow = QRadialGradient(cx, cy, radius * 2.0)
        glow.setColorAt(0.0, QColor(primary.red(), primary.green(), primary.blue(), 85))
        glow.setColorAt(0.55, QColor(secondary.red(), secondary.green(), secondary.blue(), 35))
        glow.setColorAt(1.0, QColor(secondary.red(), secondary.green(), secondary.blue(), 0))
        painter.setPen(Qt.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(int(cx - radius * 2), int(cy - radius * 2), int(radius * 4), int(radius * 4))

        painter.save()
        painter.translate(cx, cy)
        painter.rotate(math.degrees(self._phase) * 0.45)
        ring_pen = QPen(QColor(highlight.red(), highlight.green(), highlight.blue(), 110), max(1.0, side * 0.009))
        painter.setPen(ring_pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(int(-radius * 1.28), int(-radius * 0.78), int(radius * 2.56), int(radius * 1.56))
        painter.rotate(90)
        ring_pen.setColor(QColor(primary.red(), primary.green(), primary.blue(), 100))
        ring_pen.setWidthF(max(1.0, side * 0.007))
        painter.setPen(ring_pen)
        painter.drawEllipse(int(-radius * 1.18), int(-radius * 0.68), int(radius * 2.36), int(radius * 1.36))
        painter.restore()

        core = QRadialGradient(cx - radius * 0.28, cy - radius * 0.34, radius * 1.65)
        core.setColorAt(0.0, QColor("#FFFFFF"))
        core.setColorAt(0.14, highlight)
        core.setColorAt(0.50, primary)
        core.setColorAt(0.82, secondary)
        core.setColorAt(1.0, QColor("#17152E"))
        painter.setPen(QPen(QColor(highlight.red(), highlight.green(), highlight.blue(), 170), 1.0))
        painter.setBrush(core)
        painter.drawEllipse(int(cx - radius), int(cy - radius), int(radius * 2), int(radius * 2))

        # Rotating highlight and tiny points add a subtle sense of depth without image assets.
        painter.save()
        painter.translate(cx, cy)
        painter.rotate(math.degrees(self._phase))
        for angle in (18, 138, 258):
            painter.save()
            painter.rotate(angle)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(220, 226, 255, 190))
            painter.drawEllipse(int(radius * 1.35), -2, 4, 4)
            painter.restore()
        painter.restore()
