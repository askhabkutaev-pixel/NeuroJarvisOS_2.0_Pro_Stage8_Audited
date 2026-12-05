from __future__ import annotations

import logging
import math
import os
import threading
import time

import cv2
from PyQt5.QtCore import QThread, pyqtSignal
from PyQt5.QtGui import QImage

log = logging.getLogger(__name__)

# Угол поворота камеры с телефона: 0, 90, 180 или 270 градусов (90 или 270 делают вертикальный телефон горизонтальным)
CAMERA_ROTATION = 90


class CameraWorker(QThread):
    frame_ready = pyqtSignal(QImage)
    gesture_detected = pyqtSignal(str)
    status_changed = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(
        self, camera_index: int | str = 0, parent=None, *, target_fps: int = 15,
        frame_width: int = 640, frame_height: int = 480,
    ) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self.target_fps = max(5, min(30, int(target_fps)))
        self.frame_width = max(320, min(1280, int(frame_width)))
        self.frame_height = max(240, min(720, int(frame_height)))
        self.rotation = CAMERA_ROTATION
        self._stop_event = threading.Event()
        self._gestures_enabled = False
        # Recognition is passive by default. Cursor/mouse actions require a second explicit opt-in.
        self._mouse_control_enabled = False
        self._last_scroll_time = 0.0
        self._last_gesture = ""
        self._last_gesture_time = 0.0
        self._last_click_time = 0.0
        self._smooth_x: float | None = None
        self._smooth_y: float | None = None

    def set_gestures_enabled(self, enabled: bool) -> None:
        self._gestures_enabled = bool(enabled)
        if not self._gestures_enabled:
            self._mouse_control_enabled = False

    def set_mouse_control_enabled(self, enabled: bool) -> None:
        self._mouse_control_enabled = bool(enabled) and self._gestures_enabled

    def set_rotation(self, angle: int) -> None:
        self.rotation = angle % 360

    def stop(self) -> None:
        self._stop_event.set()

    @staticmethod
    def _rotate_frame(frame, angle: int):
        if angle == 90:
            return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
        if angle == 180:
            return cv2.rotate(frame, cv2.ROTATE_180)
        if angle == 270:
            return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
        return frame

    @staticmethod
    def _classify_hand(hand_landmarks) -> tuple[str | None, float, float]:
        lm = hand_landmarks.landmark
        extended = []
        for tip, pip in ((8, 6), (12, 10), (16, 14), (20, 18)):
            extended.append(lm[tip].y < lm[pip].y)

        ix, iy = lm[8].x, lm[8].y
        tx, ty = lm[4].x, lm[4].y
        pinch_dist = math.hypot(ix - tx, iy - ty)

        if pinch_dist < 0.052 and not extended[1] and not extended[2]:
            return "PINCH · КЛИК", ix, iy

        count = sum(extended)
        if count >= 4:
            return "OPEN PALM · ПАУЗА", ix, iy
        if count == 0:
            return "FIST · СТОП", ix, iy
        if extended[0] and extended[1] and not extended[2] and not extended[3]:
            return "SCROLL · ПРОКРУТКА", ix, iy
        if extended[0] and not any(extended[1:]):
            return "POINT · КУРСОР", ix, iy
        return None, ix, iy

    def _open_camera(self, backend: int):
        """Open a configured DroidCam HTTP stream or a local camera index."""
        source = str(self.camera_index).strip()
        if source.lower().startswith(("http://", "https://")):
            from urllib.parse import urlparse
            parsed = urlparse(source)
            if (
                parsed.scheme.lower() not in {"http", "https"}
                or not parsed.hostname
                or any(char.isspace() for char in parsed.netloc)
                or parsed.username is not None
                or parsed.password is not None
            ):
                return None, source
            backends = []
            if hasattr(cv2, "CAP_FFMPEG"):
                backends.append(cv2.CAP_FFMPEG)
            backends.append(cv2.CAP_ANY)
            seen = set()
            for selected_backend in backends:
                if selected_backend in seen:
                    continue
                seen.add(selected_backend)
                capture = cv2.VideoCapture(source, selected_backend)
                if capture.isOpened():
                    ok, _ = capture.read()
                    if ok:
                        return capture, source
                capture.release()
            return None, source

        try:
            preferred = max(0, int(source))
        except (TypeError, ValueError):
            preferred = 0
        candidates = [preferred] + [index for index in range(3) if index != preferred]
        for index in candidates:
            cap = cv2.VideoCapture(index, backend)
            if cap.isOpened():
                ok, _ = cap.read()
                if ok:
                    return cap, index
            cap.release()
        return None, preferred

    def run(self) -> None:
        capture = None
        hands = None
        pyautogui = None
        screen_w, screen_h = 1920, 1080
        try:
            import pyautogui as pag
            # Keep PyAutoGUI's corner fail-safe enabled for user-controlled stop.
            pag.FAILSAFE = True
            pag.PAUSE = 0
            pyautogui = pag
            screen_w, screen_h = pyautogui.size()
        except Exception:
            log.warning("pyautogui не установлен, управление мышью отключено")

        try:
            backend = cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY
            capture, active_idx = self._open_camera(backend)
            if capture is None:
                self.failed.emit("Не удалось открыть камеру или DroidCam. Проверьте Wi-Fi и приложение.")
                return

            # Request a bounded preview profile. Drivers may ignore these hints;
            # the worker still adapts its frame pacing independently.
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.frame_width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.frame_height)
            capture.set(cv2.CAP_PROP_FPS, self.target_fps)
            if hasattr(cv2, "CAP_PROP_BUFFERSIZE"):
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)

            mp_hands = None
            mp_draw = None
            if self._gestures_enabled:
                try:
                    import mediapipe as mp
                    mp_hands = mp.solutions.hands
                    mp_draw = mp.solutions.drawing_utils
                    hands = mp_hands.Hands(
                        static_image_mode=False,
                        max_num_hands=1,
                        model_complexity=0,
                        min_detection_confidence=0.55,
                        min_tracking_confidence=0.5,
                    )
                    mouse_note = " + управление мышью" if pyautogui else ""
                    self.status_changed.emit(f"Камера активна · жесты{mouse_note}")
                except Exception as exc:
                    self.failed.emit(f"MediaPipe недоступен: {exc}. Установите VC++ Redistributable x64.")
                    self._gestures_enabled = False
            else:
                self.status_changed.emit("Камера активна")

            target_interval = 1.0 / self.target_fps
            margin_x, margin_y = 0.16, 0.16

            while not self._stop_event.is_set():
                tick = time.monotonic()
                ok, frame = capture.read()
                if not ok:
                    self.failed.emit("Камера перестала возвращать кадры.")
                    break

                frame = self._rotate_frame(frame, self.rotation)
                frame = cv2.flip(frame, 1)
                h, w, _ = frame.shape

                rgb_frame = None
                if self._gestures_enabled and hands is not None:
                    x1, y1 = int(w * margin_x), int(h * margin_y)
                    x2, y2 = int(w * (1.0 - margin_x)), int(h * (1.0 - margin_y))
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (165, 110, 235), 2)

                    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    result = hands.process(rgb_frame)
                    if result.multi_hand_landmarks:
                        hand_lm = result.multi_hand_landmarks[0]
                        gesture, ix, iy = self._classify_hand(hand_lm)
                        now = time.monotonic()

                        if gesture and (gesture != self._last_gesture or now - self._last_gesture_time > 1.5):
                            self._last_gesture = gesture
                            self._last_gesture_time = now
                            self.gesture_detected.emit(gesture)

                        if pyautogui is not None and self._mouse_control_enabled and gesture:
                            if gesture.startswith("POINT"):
                                norm_x = min(max((ix - margin_x) / (1.0 - 2 * margin_x), 0.0), 1.0)
                                norm_y = min(max((iy - margin_y) / (1.0 - 2 * margin_y), 0.0), 1.0)
                                target_x = norm_x * screen_w
                                target_y = norm_y * screen_h
                                if self._smooth_x is None or self._smooth_y is None:
                                    self._smooth_x, self._smooth_y = target_x, target_y
                                else:
                                    self._smooth_x += (target_x - self._smooth_x) * 0.35
                                    self._smooth_y += (target_y - self._smooth_y) * 0.35
                                pyautogui.moveTo(int(self._smooth_x), int(self._smooth_y))
                                cv2.circle(frame, (int(ix * w), int(iy * h)), 10, (120, 255, 180), -1)

                            elif gesture.startswith("PINCH"):
                                if now - self._last_click_time > 0.65:
                                    self._last_click_time = now
                                    pyautogui.click()
                                cv2.circle(frame, (int(ix * w), int(iy * h)), 14, (255, 90, 160), -1)

                            elif gesture.startswith("SCROLL"):
                                if now - self._last_scroll_time >= 0.25:
                                    self._last_scroll_time = now
                                    if iy < 0.42:
                                        pyautogui.scroll(120)
                                    elif iy > 0.58:
                                        pyautogui.scroll(-120)

                            else:
                                self._smooth_x = None
                                self._smooth_y = None

                        if mp_hands and mp_draw:
                            mp_draw.draw_landmarks(frame, hand_lm, mp_hands.HAND_CONNECTIONS)

                        if gesture:
                            cv2.putText(
                                frame, gesture, (18, 36),
                                cv2.FONT_HERSHEY_SIMPLEX, 0.85, (215, 185, 255), 2, cv2.LINE_AA
                            )

                if rgb_frame is None:
                    rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                height, width, channels = rgb_frame.shape
                qimage = QImage(rgb_frame.data, width, height, channels * width, QImage.Format_RGB888).copy()
                self.frame_ready.emit(qimage)

                remaining = target_interval - (time.monotonic() - tick)
                if remaining > 0:
                    self._stop_event.wait(remaining)
        except Exception as exc:
            log.exception("Camera worker failed")
            self.failed.emit(f"Ошибка камеры: {exc}")
        finally:
            if hands is not None:
                try:
                    hands.close()
                except Exception:
                    pass
            if capture is not None:
                capture.release()
            self.status_changed.emit("Камера остановлена")
