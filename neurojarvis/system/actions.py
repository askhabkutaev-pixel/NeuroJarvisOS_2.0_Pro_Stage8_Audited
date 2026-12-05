from __future__ import annotations

"""Safe Windows actions and resilient single-threaded Playwright automation."""

import ast
import atexit
import base64
import json
import logging
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import webbrowser
from concurrent.futures import Future, TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)
_CHROME_EXECUTABLE_OVERRIDE = ""

_ACTION_PLAN_LOCK = threading.RLock()
_ACTION_PLAN_THREADS: dict[threading.Thread, threading.Event] = {}


def active_action_plan_threads() -> tuple[threading.Thread, ...]:
    """Return currently executing AI action plans; used by orderly app shutdown."""
    with _ACTION_PLAN_LOCK:
        dead = [thread for thread in _ACTION_PLAN_THREADS if not thread.is_alive()]
        for thread in dead:
            _ACTION_PLAN_THREADS.pop(thread, None)
        return tuple(_ACTION_PLAN_THREADS)


def cancel_action_plans() -> None:
    """Request cooperative cancellation before the desktop application closes."""
    with _ACTION_PLAN_LOCK:
        events = tuple(_ACTION_PLAN_THREADS.values())
    for event in events:
        event.set()


def _run_tracked_action_plan(steps, on_result, confirmation_callback, cancel_event):
    current = threading.current_thread()
    try:
        _execute_step_list(steps, on_result, confirmation_callback, cancel_event=cancel_event)
    finally:
        with _ACTION_PLAN_LOCK:
            _ACTION_PLAN_THREADS.pop(current, None)

try:
    from ..agent.actions import ActionValidator, ALLOWED_TOOLS
    from ..agent.json_repair import repair_json
except Exception:  # Allows isolated unit tests and direct module inspection.
    repair_json = None
    ActionValidator = None  # type: ignore[assignment,misc]
    # Without the strict schema validator, do not accept model-generated actions.
    # The executor must fail closed rather than rely on a weaker name-only allowlist.
    ALLOWED_TOOLS = ()


# ============================================================
# URL, browser launch, focus and typing helpers
# ============================================================


def _build_url(host: str, path: str = "/", params: dict | None = None) -> str:
    """Build HTTPS URLs without ever producing https://https://host."""
    clean_host = re.sub(r"^https?://", "", str(host).strip(), flags=re.IGNORECASE).strip("/")
    clean_path = "/" + str(path).lstrip("/") if path else ""
    url = f"https://{clean_host}{clean_path}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    return url


def _validate_http_url(url: str) -> str:
    value = str(url).strip()
    explicit_scheme = re.match(r"^([a-z][a-z0-9+.-]*):", value, flags=re.IGNORECASE)
    if explicit_scheme and explicit_scheme.group(1).lower() not in {"http", "https"}:
        raise ValueError("Разрешены только HTTP/HTTPS URL")
    if not re.match(r"^https?://", value, flags=re.IGNORECASE):
        value = "https://" + value
    parsed = urllib.parse.urlparse(value)
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ValueError("Некорректный порт URL") from exc
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or not parsed.hostname
        or any(ch.isspace() for ch in parsed.netloc)
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ValueError("Разрешены только корректные HTTP/HTTPS URL")
    return value


def _find_chrome_exe() -> str | None:
    override = _CHROME_EXECUTABLE_OVERRIDE.strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return str(candidate)
        log.warning("Configured Chrome executable does not exist: %s", candidate)
    candidates = [
        Path(os.getenv("PROGRAMFILES", r"C:\Program Files")) / r"Google\Chrome\Application\chrome.exe",
        Path(os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / r"Google\Chrome\Application\chrome.exe",
        Path(os.getenv("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
    ]
    for path in candidates:
        try:
            if path.is_file():
                return str(path)
        except OSError:
            continue
    return None


def open_in_chrome(url: str) -> bool:
    try:
        safe_url = _validate_http_url(url)
    except ValueError:
        log.exception("Blocked invalid browser URL: %r", url)
        return False
    chrome = _find_chrome_exe()
    if chrome:
        try:
            subprocess.Popen([chrome, safe_url], shell=False)
            return True
        except Exception:
            log.exception("Could not start Chrome, falling back to webbrowser")
    try:
        return bool(webbrowser.open(safe_url, new=2))
    except Exception:
        log.exception("webbrowser.open failed")
        return False


def _pg():
    try:
        import pyautogui
        pyautogui.FAILSAFE = True
        pyautogui.PAUSE = 0.04
        return pyautogui
    except Exception:
        return None


def _focus_and_maximize_chrome(click_center: bool = True) -> bool:
    """Focus Chrome without clicking the video surface (which could pause it).

    ``click_center`` remains as a compatibility argument.  The click is made
    on the tab/title strip near the top edge, never at the player centre.
    """
    try:
        import pygetwindow as gw
        pg = _pg()
        windows = [window for window in gw.getAllWindows() if window.title and "chrome" in window.title.lower()]
        if not windows:
            windows = [window for window in gw.getWindowsWithTitle("Google Chrome") if window.title]
        if not windows:
            return False
        win = windows[0]
        try:
            if win.isMinimized:
                win.restore()
        except Exception:
            pass
        try:
            win.activate()
        except Exception:
            log.debug("Chrome activate returned an OS-level error", exc_info=True)
        time.sleep(0.25)
        try:
            if not win.isMaximized and pg:
                pg.hotkey("win", "up")
                time.sleep(0.35)
        except Exception:
            pass
        if click_center and pg:
            try:
                # Safe upper browser frame/tab strip. Do not click the video element.
                x = max(2, int(win.left + max(30, win.width * 0.36)))
                y = max(2, int(win.top + 10))
                pg.click(x, y)
            except Exception:
                log.debug("Safe Chrome frame click failed", exc_info=True)
        return True
    except Exception:
        log.debug("Failed to focus Chrome window", exc_info=True)
        return False


def _type_unicode_text(text: str) -> bool:
    """Paste Unicode through an encoded PowerShell command, without shell interpolation."""
    if not text:
        return True
    pg = _pg()
    if pg is None:
        return False
    try:
        # JSON encoding protects quotes, newlines and Cyrillic. EncodedCommand
        # avoids command-line quoting and PowerShell's stdin encoding ambiguity.
        json_value = json.dumps(str(text), ensure_ascii=True).replace("'", "''")
        script = f"$value = ConvertFrom-Json -InputObject '{json_value}'; Set-Clipboard -Value $value"
        encoded = base64.b64encode(script.encode("utf-16le")).decode("ascii")
        subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            check=True,
            timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        time.sleep(0.12)
        pg.hotkey("ctrl", "v")
        return True
    except Exception:
        log.exception("Unicode clipboard paste failed")
        try:
            import pyperclip  # Optional fallback, not a required dependency.
            pyperclip.copy(str(text))
            pg.hotkey("ctrl", "v")
            return True
        except Exception:
            log.exception("Unicode text paste fallback failed")
            return False


# ============================================================
# Playwright persistent browser session: all Playwright calls on one thread
# ============================================================


class _BrowserSession:
    """Single-owner Playwright runtime with serialized commands and recovery.

    The Chromium window may be closed manually.  The owner thread detects a
    closed context/page and recreates it before the next browser operation.
    """

    _instance: "_BrowserSession | None" = None
    _class_lock = threading.Lock()

    @classmethod
    def get(cls) -> "_BrowserSession":
        with cls._class_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def __init__(self) -> None:
        self._cmd_queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._init_lock = threading.Lock()
        self._healthy = False
        self._startup_error: Exception | None = None
        self._playwright = None
        self._context = None
        self._main_page = None
        self._shutdown = threading.Event()
        self._user_data = Path(tempfile.gettempdir()) / "neurojarvis_browser_profile"
        self._executable_path = ""

    def is_healthy(self) -> bool:
        return bool(self._healthy and self._thread is not None and self._thread.is_alive())

    def _ensure_started(self) -> None:
        with self._init_lock:
            thread_alive = self._thread is not None and self._thread.is_alive()
            if not thread_alive:
                self._ready.clear()
                self._startup_error = None
                self._shutdown.clear()
                self._thread = threading.Thread(
                    target=self._thread_main,
                    name="NeuroJarvis-Playwright",
                    daemon=True,
                )
                self._thread.start()
        if not self._ready.wait(timeout=35):
            raise RuntimeError("Playwright не запустился за 35 секунд")
        # A transient context launch error is retried by the owner thread.  Do
        # not spawn a second thread while the original is still alive.
        if self._thread is None or not self._thread.is_alive():
            raise RuntimeError(f"Playwright startup failed: {self._startup_error or 'unknown error'}")
        if self._startup_error is not None and not self._healthy:
            raise RuntimeError(f"Playwright session is unavailable: {self._startup_error}")

    def submit(self, fn: Callable) -> Future:
        """Queue a Playwright callback without blocking the caller."""
        self._ensure_started()
        future: Future = Future()
        self._cmd_queue.put((fn, future))
        return future

    def run(self, fn: Callable, timeout: float = 120.0):
        future = self.submit(fn)
        try:
            return future.result(timeout=timeout)
        except FutureTimeout as exc:
            future.cancel()
            raise TimeoutError(f"Операция браузера превысила лимит {timeout:.0f} сек.") from exc

    def run_if_running(self, fn: Callable, timeout: float = 15.0):
        if self._thread is None or not self._thread.is_alive():
            return None
        future: Future = Future()
        self._cmd_queue.put((fn, future))
        try:
            return future.result(timeout=timeout)
        except Exception:
            log.warning("Browser command failed; a later command will recreate the session", exc_info=True)
            return None

    def close(self, timeout: float = 5.0) -> bool:
        """Stop the owner thread and close Chromium on its owning thread."""
        self._shutdown.set()
        thread = self._thread
        if thread is None or not thread.is_alive():
            return True
        self._cmd_queue.put(None)
        if thread is threading.current_thread():
            return False
        thread.join(max(0.1, timeout))
        return not thread.is_alive()

    def _launch_context(self) -> None:
        if self._playwright is None:
            from playwright.sync_api import sync_playwright
            self._playwright = sync_playwright().start()
        self._user_data.mkdir(parents=True, exist_ok=True)
        launch_options = {
            "user_data_dir": str(self._user_data),
            "headless": False,
            "no_viewport": True,
            "locale": "ru-RU",
            "args": [
                "--start-maximized",
                "--autoplay-policy=no-user-gesture-required",
                "--disable-notifications",
            ],
        }
        if self._executable_path:
            launch_options["executable_path"] = self._executable_path
        self._context = self._playwright.chromium.launch_persistent_context(**launch_options)
        pages = self._context.pages
        self._main_page = pages[-1] if pages else self._context.new_page()
        self._healthy = True
        self._startup_error = None

    def apply_configuration(self, profile_dir: Path | None, executable_path: str) -> bool:
        """Apply browser preferences on the Playwright owner thread."""
        changed = False
        if profile_dir is not None and profile_dir != self._user_data:
            profile_dir.mkdir(parents=True, exist_ok=True)
            self._user_data = profile_dir
            changed = True
        normalized_executable = executable_path.strip()
        if normalized_executable != self._executable_path:
            self._executable_path = normalized_executable
            changed = True
        if changed:
            self._reset_playwright()
        return True

    def _context_is_closed(self) -> bool:
        if self._context is None:
            return True
        try:
            # Accessing pages is a safe liveness probe, only from owner thread.
            _ = self._context.pages
            return False
        except Exception:
            return True

    def _reset_playwright(self) -> None:
        """Recreate the persistent context; if needed, restart Playwright itself."""
        self._healthy = False
        old_context = self._context
        self._context = None
        self._main_page = None
        try:
            if old_context is not None:
                old_context.close()
        except Exception:
            pass
        try:
            self._launch_context()
            return
        except Exception as first_error:
            log.warning("Chromium context restart failed once: %s", first_error)
        try:
            if self._playwright is not None:
                self._playwright.stop()
        except Exception:
            pass
        self._playwright = None
        time.sleep(0.6)
        self._launch_context()

    def _ensure_page(self):
        if self._context_is_closed():
            self._reset_playwright()
        try:
            if self._main_page is not None and not self._main_page.is_closed():
                return self._main_page
        except Exception:
            pass
        try:
            pages = self._context.pages
            self._main_page = pages[-1] if pages else self._context.new_page()
        except Exception:
            self._reset_playwright()
            self._main_page = self._context.new_page()
        return self._main_page

    @staticmethod
    def _looks_closed_error(exc: Exception) -> bool:
        message = str(exc).lower()
        return any(token in message for token in (
            "targetclosederror", "target page, context or browser has been closed",
            "browser has been closed", "context has been closed", "page has been closed",
        ))

    def _thread_main(self) -> None:
        try:
            try:
                self._launch_context()
            except Exception as exc:
                self._startup_error = exc
                log.warning("Initial Chromium launch failed; recovery loop remains active: %s", exc)
            self._ready.set()

            while not self._shutdown.is_set():
                try:
                    item = self._cmd_queue.get(timeout=1.0)
                except queue.Empty:
                    if self._context_is_closed():
                        try:
                            self._reset_playwright()
                        except Exception as exc:
                            self._startup_error = exc
                            self._healthy = False
                            log.warning("Chromium recovery attempt failed: %s", exc)
                            time.sleep(1.0)
                    else:
                        # Recreate a tab if the user closed only the last page.
                        try:
                            self._ensure_page()
                        except Exception:
                            log.debug("Page health check failed", exc_info=True)
                    continue

                if item is None:
                    break
                fn, future = item
                try:
                    page = self._ensure_page()
                    result = fn(page, self._context)
                    if not future.done():
                        future.set_result(result)
                except Exception as exc:
                    if self._looks_closed_error(exc):
                        try:
                            self._reset_playwright()
                            page = self._ensure_page()
                            result = fn(page, self._context)
                            if not future.done():
                                future.set_result(result)
                            continue
                        except Exception as retry_exc:
                            exc = retry_exc
                    if not future.done():
                        future.set_exception(exc)
                    log.warning("Browser action failed: %s", exc, exc_info=True)
        except Exception as exc:
            self._startup_error = exc
            log.exception("Playwright owner thread crashed")
        finally:
            self._healthy = False
            self._ready.set()
            try:
                if self._context is not None:
                    self._context.close()
            except Exception:
                pass
            try:
                if self._playwright is not None:
                    self._playwright.stop()
            except Exception:
                pass
            pending_error = RuntimeError("Браузерный сеанс NeuroJarvis остановлен")
            while True:
                try:
                    pending = self._cmd_queue.get_nowait()
                except queue.Empty:
                    break
                if pending is not None:
                    pending_future = pending[1]
                    if not pending_future.done():
                        pending_future.set_exception(pending_error)
            self._main_page = None
            self._context = None
            self._playwright = None


_BROWSER = _BrowserSession.get()
atexit.register(_BROWSER.close)


def configure_browser(profile_dir: str = "", executable_path: str = "") -> None:
    """Persistently configure the managed browser profile and optional executable."""
    global _CHROME_EXECUTABLE_OVERRIDE
    clean_executable = str(executable_path or "").strip()
    if clean_executable:
        exe = Path(clean_executable).expanduser().resolve()
        if not exe.is_file() or exe.suffix.casefold() != ".exe":
            raise ValueError("Путь к браузеру должен указывать на существующий .exe-файл.")
        clean_executable = str(exe)

    profile = None
    if str(profile_dir or "").strip():
        profile = Path(profile_dir).expanduser().resolve()
        profile.mkdir(parents=True, exist_ok=True)

    _CHROME_EXECUTABLE_OVERRIDE = clean_executable
    thread = _BROWSER._thread
    if thread is not None and thread.is_alive():
        try:
            future = _BROWSER.submit(
                lambda page, context: _BROWSER.apply_configuration(profile, clean_executable)
            )

            def report_configuration_result(completed: Future) -> None:
                try:
                    completed.result()
                except Exception:
                    log.exception("Could not apply live browser configuration")

            future.add_done_callback(report_configuration_result)
        except Exception:
            log.exception("Could not queue live browser configuration")
            raise
    else:
        if profile is not None:
            _BROWSER._user_data = profile
        _BROWSER._executable_path = clean_executable


# ============================================================
# Browser search and video player helpers
# ============================================================


def _all_frames(page) -> list:
    try:
        frames = list(page.frames)
    except Exception:
        frames = []
    try:
        main = page.main_frame
    except Exception:
        main = None
    ordered = []
    if main is not None:
        ordered.append(main)
    for frame in frames:
        if frame is not None and frame not in ordered:
            ordered.append(frame)
    return ordered


def _find_video_frame(page):
    for frame in _all_frames(page):
        try:
            if frame.locator("video").count() > 0:
                return frame
        except Exception:
            continue
    return None


def _safe_goto(page, url: str, timeout: int = 25000) -> bool:
    try:
        page.goto(_validate_http_url(url), wait_until="domcontentloaded", timeout=timeout)
        return True
    except Exception as exc:
        log.warning("Navigation failed for %s: %s", url, exc)
        return False


def _is_captcha_page(page) -> bool:
    try:
        body = (page.locator("body").inner_text(timeout=1200) or "").lower()
    except Exception:
        return False
    markers = (
        "captcha", "verify you are human", "unusual traffic", "проверка безопасности",
        "подтвердите, что вы не робот", "я не робот",
    )
    return any(marker in body for marker in markers)


def _decode_search_href(href: str) -> str:
    # Parse before decoding: unquoting the whole DDG URL first would turn an
    # encoded %26 inside uddg= into a query separator and truncate the target.
    raw = str(href).strip()
    try:
        parsed = urllib.parse.urlparse(raw)
        query = urllib.parse.parse_qs(parsed.query, keep_blank_values=False)
        target = query.get("uddg", [None])[0]
        if target:
            raw = urllib.parse.unquote(target)
        elif parsed.netloc.lower().endswith("duckduckgo.com") and parsed.path.startswith("/l/"):
            return ""
    except Exception:
        return ""
    if raw.startswith("//"):
        raw = "https:" + raw
    return raw


def _is_organic_link(href: str, query_lower: str = "") -> bool:
    try:
        parsed = urllib.parse.urlparse(href)
    except Exception:
        return False
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or len(href) < 12:
        return False
    host = parsed.netloc.lower().split(":", 1)[0]
    blocked = (
        "duckduckgo.com", "google.", "bing.com", "yandex.", "ya.ru", "mail.ru",
        "doubleclick", "adservice", "facebook.com", "wikipedia.org",
    )
    return not any(part in host for part in blocked)


def _ddg_results(page, query: str) -> list[str]:
    search_url = _build_url("html.duckduckgo.com", "/html/", {"q": query})
    if not _safe_goto(page, search_url):
        return []
    try:
        page.wait_for_timeout(1200)
    except Exception:
        pass
    if _is_captcha_page(page):
        log.warning("DuckDuckGo displayed a verification challenge; no challenge bypass is attempted")
        return []
    urls: list[str] = []
    try:
        links = page.locator("a.result__a, a[href*='uddg=']").all()
    except Exception:
        links = []
    for link in links:
        try:
            href = _decode_search_href(link.get_attribute("href") or "")
        except Exception:
            continue
        if href and _is_organic_link(href, query.lower()) and href not in urls:
            urls.append(href)
    return urls


def _clean_video_query(query: str) -> tuple[str, str]:
    raw = str(query).strip()
    low = raw.lower()
    site_hint = ""
    if any(term in low for term in ("lordfilm", "лордфильм")):
        site_hint = "lordfilm"
    elif any(term in low for term in ("вк видео", "vk video", " вк", " vk")):
        site_hint = "vk"
    elif "рутуб" in low or "rutube" in low:
        site_hint = "rutube"
    elif "youtube" in low or "ютуб" in low:
        site_hint = "youtube"
    cleaned = re.sub(
        r"\b(смотреть|онлайн|бесплатно|в\s+хорошем\s+качестве|hd|1080p|lordfilm|лордфильм|вк\s*видео|vk\s*video|vk|рутуб|rutube|youtube|ютуб)\b",
        " ", raw, flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.-") or raw
    return cleaned, site_hint


def _open_provider_search(page, provider: str, query: str) -> bool:
    if provider == "youtube":
        url = _build_url("www.youtube.com", "/results", {"search_query": query})
        selectors = ("a#video-title", "ytd-video-renderer a#thumbnail", "a[href*='/watch?v=']")
    elif provider == "rutube":
        url = _build_url("rutube.ru", "/search/", {"query": query})
        selectors = ("a[href*='/video/']", "a[data-testid*='video']")
    else:
        url = _build_url("vkvideo.ru", "/", {"q": query})
        selectors = ("a[href*='/video-']", "a[href*='/video']")
    if not _safe_goto(page, url):
        return False
    try:
        page.wait_for_timeout(2200)
    except Exception:
        pass
    if _is_captcha_page(page):
        log.warning("Video provider requested verification; user action may be required")
        return False
    for selector in selectors:
        try:
            first = page.locator(selector).first
            if first.count() and first.is_visible(timeout=900):
                first.click(timeout=2500)
                try:
                    page.wait_for_timeout(2200)
                except Exception:
                    pass
                return True
        except Exception:
            continue
    return True  # Leave a provider results page open when no first card is exposed.


def _select_season_episode(page, season: int | None, episode: int | None) -> None:
    if season is None and episode is None:
        return
    for frame in _all_frames(page):
        try:
            selects = frame.locator("select").all()
        except Exception:
            continue
        if season is not None:
            for select in selects:
                try:
                    label = (select.inner_text(timeout=700) or "").lower()
                    if "сезон" in label or "season" in label:
                        select.select_option(index=max(0, season - 1), timeout=1500)
                        page.wait_for_timeout(500)
                        break
                except Exception:
                    continue
        if episode is not None:
            for select in selects:
                try:
                    label = (select.inner_text(timeout=700) or "").lower()
                    if "сер" in label or "эпизод" in label or "episode" in label:
                        select.select_option(index=max(0, episode - 1), timeout=1500)
                        page.wait_for_timeout(500)
                        break
                except Exception:
                    continue


def _start_player(page, fullscreen: bool = True) -> bool:
    for frame in _all_frames(page):
        try:
            video = frame.locator("video").first
            if video.count() <= 0:
                continue
            try:
                video.scroll_into_view_if_needed(timeout=1500)
            except Exception:
                pass
            try:
                video.evaluate("v => { try { v.muted = false; } catch(e) {} v.play().catch(() => {}); }")
            except Exception:
                pass
            # Click an explicit Play control only when present and visible.
            try:
                buttons = frame.locator("button, [role='button']").all()[:50]
            except Exception:
                buttons = []
            for button in buttons:
                try:
                    label = ((button.get_attribute("aria-label") or "") + " " + (button.inner_text(timeout=300) or "")).lower()
                    if any(term in label for term in ("play", "воспроизвести", "смотреть")) and button.is_visible(timeout=300):
                        button.click(timeout=1200)
                        break
                except Exception:
                    continue
            # Skip only a visible, explicitly labelled skip-ad button. No ad/CAPTCHA
            # circumvention or interaction with hidden controls is performed.
            for _ in range(8):
                try:
                    page.wait_for_timeout(700)
                except Exception:
                    pass
                try:
                    buttons = frame.locator("button, [role='button']").all()[:60]
                except Exception:
                    buttons = []
                skipped = False
                for button in buttons:
                    try:
                        label = ((button.get_attribute("aria-label") or "") + " " + (button.inner_text(timeout=250) or "")).lower()
                        if any(term in label for term in ("пропустить рекламу", "пропустить", "skip ad", "skip")) and button.is_visible(timeout=250):
                            button.click(timeout=900)
                            skipped = True
                            break
                    except Exception:
                        continue
                if skipped:
                    continue
                try:
                    playing = bool(video.evaluate("v => !v.paused && v.readyState >= 2"))
                except Exception:
                    playing = False
                if playing:
                    break
            if fullscreen:
                focused = False
                try:
                    video.evaluate("v => { v.focus(); return true; }")
                    focused = True
                except Exception:
                    pass
                try:
                    if focused:
                        page.keyboard.press("f")
                    else:
                        video.evaluate("v => { if (v.requestFullscreen) v.requestFullscreen().catch(() => {}); }")
                except Exception:
                    try:
                        video.evaluate("v => { if (v.requestFullscreen) v.requestFullscreen().catch(() => {}); }")
                    except Exception:
                        pass
            return True
        except Exception:
            continue
    return False


def _open_site_by_name(page, name: str) -> bool:
    """Resolve a human-readable site name to an organic result, when possible."""
    candidates = _ddg_results(page, f"{name} официальный сайт")
    if candidates:
        return _safe_goto(page, candidates[0])
    return False


def _do_watch(page, context, query: str, season: int | None, episode: int | None, fullscreen: bool) -> bool:
    title, site_hint = _clean_video_query(query)
    try:
        page.bring_to_front()
    except Exception:
        pass

    if site_hint in {"vk", "rutube", "youtube"}:
        provider_ok = _open_provider_search(page, site_hint, title)
        if provider_ok:
            _select_season_episode(page, season, episode)
            if _start_player(page, fullscreen):
                return True
    else:
        search_query = f'site:lordfilm* "{title}"' if site_hint == "lordfilm" else f'"{title}" смотреть видео'
        candidates = _ddg_results(page, search_query)
        target = None
        if site_hint == "lordfilm":
            target = next((url for url in candidates if "lordfilm" in url.lower()), None)
        if target is None:
            # Prefer an actual media/player page over a generic article or search engine.
            preferred_hosts = ("youtube.com/watch", "youtu.be/", "rutube.ru/video/", "vkvideo.ru/video")
            target = next((url for marker in preferred_hosts for url in candidates if marker in url.lower()), None)
        if target is None and candidates:
            target = candidates[0]
        if target and _safe_goto(page, target):
            try:
                page.wait_for_timeout(1800)
            except Exception:
                pass
            _select_season_episode(page, season, episode)
            if _start_player(page, fullscreen):
                return True

    # Normal, user-visible fallback searches on mainstream video providers.
    for provider in ("rutube", "youtube", "vk"):
        if _open_provider_search(page, provider, title):
            if _start_player(page, fullscreen):
                return True
    return False


def _make_seek_cmd(seconds: int):
    def _fn(page, context) -> bool:
        frame = _find_video_frame(page)
        if frame is None:
            return False
        try:
            return bool(frame.evaluate(
                "(d) => { const v = document.querySelector('video'); if (!v) return false; "
                "v.currentTime = Math.min(Number.isFinite(v.duration) ? v.duration : Infinity, "
                "Math.max(0, v.currentTime + d)); return true; }",
                float(seconds),
            ))
        except Exception:
            log.debug("Video seek failed", exc_info=True)
            return False
    return _fn


def _make_pause_cmd():
    def _fn(page, context) -> bool:
        frame = _find_video_frame(page)
        if frame is None:
            return False
        try:
            return bool(frame.evaluate("() => { const v = document.querySelector('video'); if (!v) return false; v.pause(); return true; }"))
        except Exception:
            return False
    return _fn


def pause_managed_browser_video(timeout: float = 5.0) -> bool:
    """Pause only a video element in NeuroJarvis' already-managed Playwright session.

    This deliberately does not send global keyboard or mouse events and never
    attempts to control arbitrary desktop players.
    """
    try:
        return bool(_BROWSER.run_if_running(_make_pause_cmd(), timeout=timeout))
    except Exception:
        log.debug("No supported managed browser video could be paused", exc_info=True)
        return False


def resume_managed_browser_video(timeout: float = 5.0) -> bool:
    """Resume only a video element in the already-managed Playwright session."""
    try:
        return bool(_BROWSER.run_if_running(_make_play_cmd(), timeout=timeout))
    except Exception:
        log.debug("No supported managed browser video could be resumed", exc_info=True)
        return False


def close_managed_browser_session(timeout: float = 5.0) -> bool:
    """Stop the single Playwright owner thread during application shutdown."""
    try:
        return bool(_BROWSER.close(timeout=timeout))
    except Exception:
        log.exception("Managed browser shutdown failed")
        return False


def _make_play_cmd():
    def _fn(page, context) -> bool:
        frame = _find_video_frame(page)
        if frame is None:
            return False
        try:
            return bool(frame.evaluate("async () => { const v = document.querySelector('video'); if (!v) return false; try { await v.play(); } catch(e) { return false; } return !v.paused; }"))
        except Exception:
            return False
    return _fn


def _make_fullscreen_cmd():
    def _fn(page, context) -> bool:
        frame = _find_video_frame(page)
        if frame is None:
            return False
        try:
            return bool(frame.evaluate(
                "() => { const v = document.querySelector('video'); if (!v) return false; "
                "v.focus(); if (v.requestFullscreen) { v.requestFullscreen().catch(() => {}); return true; } return false; }"
            ))
        except Exception:
            return False
    return _fn


def _make_player_volume_cmd(direction: str, amount: int):
    def _fn(page, context) -> bool:
        frame = _find_video_frame(page)
        if frame is None:
            return False
        delta = max(0.01, amount * 0.05)
        sign = 1 if direction == "up" else -1
        try:
            if direction == "mute":
                return bool(frame.evaluate("() => { const v = document.querySelector('video'); if (!v) return false; v.muted = true; return true; }"))
            if direction == "unmute":
                return bool(frame.evaluate("() => { const v = document.querySelector('video'); if (!v) return false; v.muted = false; return true; }"))
            return bool(frame.evaluate(
                "([d, delta]) => { const v = document.querySelector('video'); if (!v) return false; "
                "v.volume = Math.min(1, Math.max(0, v.volume + d * delta)); "
                "if (v.volume > 0) v.muted = false; return true; }",
                [sign, delta],
            ))
        except Exception:
            return False
    return _fn


def _smart_browser_watch(query: str, season=None, episode=None, fullscreen: bool = True) -> bool:
    try:
        result = _BROWSER.run(
            lambda page, ctx: _do_watch(page, ctx, query, season, episode, fullscreen),
            timeout=150,
        )
        if result:
            return True
    except Exception:
        log.warning("Managed browser watch failed; trying a mainstream provider", exc_info=True)
    # Chrome fallback stays on a user-visible search page.  A CAPTCHA, when
    # presented by a site, must be completed manually by the user.
    title, _ = _clean_video_query(query)
    fallback = _build_url("www.youtube.com", "/results", {"search_query": title})
    if open_in_chrome(fallback):
        time.sleep(1.3)
        _focus_and_maximize_chrome(click_center=True)
    # False means the requested player was not confirmed as running; the
    # caller can report that this was only a fallback search page.
    return False


# ============================================================
# Safe application / window discovery and management
# ============================================================


KNOWN_SITES = {
    "ютуб": "https://www.youtube.com", "youtube": "https://www.youtube.com",
    "вк": "https://vk.com", "vk": "https://vk.com",
    "вк видео": "https://vkvideo.ru", "vk video": "https://vkvideo.ru",
    "рутуб": "https://rutube.ru", "rutube": "https://rutube.ru",
    "кинопоиск": "https://www.kinopoisk.ru", "kinopoisk": "https://www.kinopoisk.ru",
    "твич": "https://www.twitch.tv", "twitch": "https://www.twitch.tv",
    "озон": "https://www.ozon.ru", "ozon": "https://www.ozon.ru",
    "вайлдберриз": "https://www.wildberries.ru", "wildberries": "https://www.wildberries.ru",
    "телеграм": "https://web.telegram.org", "telegram": "https://web.telegram.org",
}

APP_ALIASES = {
    "блокнот": "notepad", "notepad": "notepad",
    "калькулятор": "calc", "кальк": "calc", "calc": "calc", "calculator": "calc",
    "проводник": "explorer", "explorer": "explorer",
    "диспетчер задач": "taskmgr", "task manager": "taskmgr", "taskmgr": "taskmgr",
    "настройки": "settings", "параметры": "settings", "settings": "settings",
    "хром": "chrome", "chrome": "chrome", "браузер": "chrome",
    "телеграм": "telegram", "telegram": "telegram",
    "стим": "steam", "steam": "steam",
    "дискорд": "discord", "discord": "discord",
    "кс": "cs", "cs": "cs", "cs2": "cs", "counter strike": "cs",
    "дота": "dota2", "дота 2": "dota2", "dota": "dota2", "dota 2": "dota2",
    "танки": "worldoftanks", "world of tanks": "worldoftanks", "wot": "worldoftanks",
    "командная строка": "cmd", "cmd": "cmd", "терминал": "cmd",
}

_STANDARD_APPS = {
    "notepad": [["notepad.exe"]],
    "calc": [["calc.exe"]],
    "explorer": [["explorer.exe"]],
    "taskmgr": [["taskmgr.exe"]],
    "cmd": [["cmd.exe"]],
    "settings": [["ms-settings:"]],
    "chrome": [],
    "steam": [],
    "telegram": [],
    "discord": [],
    "cs": [],
    "dota2": [],
    "worldoftanks": [],
}

_PROTECTED_PROCESSES = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe",
    "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "svchost.exe",
    "fontdrvhost.exe", "dwm.exe", "ntoskrnl.exe", "explorer.exe",
}


def _normalize_name(value: str) -> str:
    return re.sub(r"[^a-zа-яё0-9]+", "", str(value).casefold())


def _shortcut_roots() -> list[Path]:
    roots = [
        Path(os.getenv("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.getenv("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        Path.home() / "Desktop",
        Path(os.getenv("PUBLIC", r"C:\Users\Public")) / "Desktop",
    ]
    return [root for root in roots if root.exists()]


def _find_start_menu_shortcut(app_name: str) -> Path | None:
    wanted = _normalize_name(app_name)
    if not wanted:
        return None
    candidates: list[tuple[int, Path]] = []
    for root in _shortcut_roots():
        try:
            count = 0
            for directory, subdirs, files in os.walk(root):
                subdirs[:] = [name for name in subdirs if name.lower() not in {"windows", "uninstall"}]
                for filename in files:
                    if not filename.lower().endswith(".lnk"):
                        continue
                    count += 1
                    if count > 5000:
                        break
                    stem = _normalize_name(Path(filename).stem)
                    if not stem:
                        continue
                    if stem == wanted:
                        return Path(directory) / filename
                    if wanted in stem or stem in wanted:
                        score = min(len(stem), len(wanted))
                        candidates.append((score, Path(directory) / filename))
                if count > 5000:
                    break
        except OSError:
            continue
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def _find_registered_app(app_name: str) -> Path | None:
    """Resolve a conventional App Paths registry entry (Windows only)."""
    if os.name != "nt":
        return None
    safe_name = Path(str(app_name).strip()).name
    if not safe_name or any(char in safe_name for char in "\\/:*?\"<>|"):
        return None
    candidates = [safe_name] if safe_name.lower().endswith(".exe") else [safe_name + ".exe"]
    try:
        import winreg
        roots = (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE)
        for root in roots:
            for candidate in candidates:
                key_path = rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{candidate}"
                try:
                    with winreg.OpenKey(root, key_path) as key:
                        registered, _ = winreg.QueryValueEx(key, None)
                    path = Path(str(registered).strip('"'))
                    if path.is_file():
                        return path
                except OSError:
                    continue
    except Exception:
        log.debug("App Paths registry lookup failed", exc_info=True)
    return None


def _standard_app_paths(app: str) -> list[Path]:
    local = Path(os.getenv("LOCALAPPDATA", ""))
    program_files = Path(os.getenv("PROGRAMFILES", r"C:\Program Files"))
    program_files_x86 = Path(os.getenv("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
    appdata = Path(os.getenv("APPDATA", ""))
    mapping = {
        "chrome": [program_files / r"Google\Chrome\Application\chrome.exe", program_files_x86 / r"Google\Chrome\Application\chrome.exe", local / r"Google\Chrome\Application\chrome.exe"],
        "steam": [program_files_x86 / r"Steam\steam.exe", program_files / r"Steam\steam.exe", Path(r"C:\Steam\steam.exe")],
        "telegram": [appdata / r"Telegram Desktop\Telegram.exe", local / r"Programs\Telegram Desktop\Telegram.exe"],
        "discord": [],
        "cs": [program_files_x86 / r"Steam\steam.exe", program_files / r"Steam\steam.exe"],
        "dota2": [program_files_x86 / r"Steam\steam.exe", program_files / r"Steam\steam.exe"],
        "worldoftanks": [program_files / r"World_of_Tanks\WorldOfTanks.exe", Path(r"C:\Games\World_of_Tanks\WorldOfTanks.exe")],
    }
    if app == "discord":
        discord_root = local / "Discord"
        try:
            versions = sorted(discord_root.glob("app-*/Discord.exe"), key=lambda item: item.parent.name, reverse=True)
            if versions:
                return versions + [local / r"Programs\Discord\Discord.exe"]
        except OSError:
            pass
        return [local / r"Programs\Discord\Discord.exe"]
    return mapping.get(app, [])


def _launch_app(name: str) -> tuple[bool, str]:
    requested = str(name).strip()
    if not requested:
        return False, "Не указано приложение."
    app = APP_ALIASES.get(requested.casefold(), requested.casefold())
    if app == "settings":
        try:
            os.startfile("ms-settings:")  # type: ignore[attr-defined]
            return True, "Открываю параметры Windows."
        except Exception as exc:
            return False, f"Не удалось открыть параметры: {exc}"
    if app in {"cs", "dota2"}:
        steam_exe = _find_registered_app("steam.exe")
        if steam_exe is None:
            steam_exe = next((candidate for candidate in _standard_app_paths("steam") if candidate.is_file()), None)
        steam_shortcut = _find_start_menu_shortcut("Steam")
        if steam_exe is not None or steam_shortcut is not None:
            game_uri = "steam://rungameid/730" if app == "cs" else "steam://rungameid/570"
            try:
                if steam_exe is not None:
                    subprocess.Popen([str(steam_exe), game_uri], shell=False)
                else:
                    os.startfile(game_uri)  # type: ignore[attr-defined]
                return True, f"Передаю Steam команду запуска {requested}."
            except Exception as exc:
                return False, f"Не удалось запустить игру через Steam: {exc}"
    if app == "chrome":
        exe = _find_chrome_exe()
        if exe:
            try:
                subprocess.Popen([exe], shell=False)
                return True, "Запускаю Google Chrome."
            except Exception as exc:
                return False, f"Не удалось запустить Chrome: {exc}"

    shortcut = _find_start_menu_shortcut(requested) or _find_start_menu_shortcut(app)
    if shortcut:
        try:
            os.startfile(str(shortcut))  # type: ignore[attr-defined]
            return True, f"Запускаю {requested} через ярлык Windows."
        except Exception:
            log.warning("Could not open Start Menu shortcut %s", shortcut, exc_info=True)

    registered_app = _find_registered_app(requested) or _find_registered_app(app)
    if registered_app is not None:
        try:
            subprocess.Popen([str(registered_app)], shell=False)
            return True, f"Запускаю {requested} через зарегистрированный путь приложения."
        except Exception:
            log.debug("Could not launch registered app %s", registered_app, exc_info=True)

    for path in _standard_app_paths(app):
        try:
            if path.is_file():
                if app in {"cs", "dota2"} and path.name.lower() == "steam.exe":
                    game_uri = "steam://rungameid/730" if app == "cs" else "steam://rungameid/570"
                    os.startfile(game_uri)  # type: ignore[attr-defined]
                    return True, f"Передаю Steam команду запуска {requested}."
                subprocess.Popen([str(path)], shell=False)
                return True, f"Запускаю {requested}."
        except Exception:
            log.debug("Could not launch candidate %s", path, exc_info=True)

    commands = _STANDARD_APPS.get(app)
    if commands:
        for command in commands:
            try:
                subprocess.Popen(command, shell=False)
                return True, f"Запускаю {requested}."
            except Exception:
                continue
    return False, f"Не нашёл ярлык или установленное приложение «{requested}». Проверьте ярлык в меню Пуск."


def _get_windows():
    try:
        import pygetwindow as gw
        return [window for window in gw.getAllWindows() if window.title]
    except Exception:
        return []


def _window_pid(window) -> int | None:
    try:
        import ctypes
        hwnd = int(getattr(window, "_hWnd"))
        pid = ctypes.c_ulong()
        ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value) or None
    except Exception:
        return None


def _force_terminate_pid(pid: int) -> tuple[bool, str]:
    try:
        import psutil
    except Exception:
        return False, "Для принудительного завершения установите psutil."
    try:
        process = psutil.Process(pid)
        name = (process.name() or "").lower()
        if int(pid) <= 4 or name in _PROTECTED_PROCESSES:
            return False, f"Отказ: {name or pid} относится к системным процессам Windows."
        try:
            current_user = os.getenv("USERNAME", "").casefold()
            process_user = (process.username() or "").split("\\")[-1].casefold()
            if current_user and process_user and process_user != current_user:
                return False, "Отказ: процесс запущен от имени другого пользователя."
        except Exception:
            pass
        process.terminate()
        try:
            process.wait(timeout=3)
        except psutil.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)
        return True, f"Процесс {name or pid} завершён."
    except psutil.NoSuchProcess:
        return True, "Приложение уже завершилось."
    except Exception as exc:
        return False, f"Не удалось завершить процесс: {exc}"


def _close_window(name: str = "", force: bool = False, confirm: Callable[[str], bool] | None = None) -> tuple[bool, str]:
    windows = _get_windows()
    target = None
    if name:
        needle = _normalize_name(name)
        target = next((window for window in windows if needle in _normalize_name(window.title)), None)
    else:
        try:
            import pygetwindow as gw
            target = gw.getActiveWindow()
        except Exception:
            target = None
    if target is None:
        return False, f"Не нашёл окно{f' «{name}»' if name else ''}."
    try:
        pid = _window_pid(target)
        try:
            target.activate()
            time.sleep(0.15)
            target.close()
        except Exception:
            pg = _pg()
            if pg:
                pg.hotkey("alt", "f4")
            else:
                return False, "Нет средства для отправки Alt+F4."
        if not force:
            return True, f"Отправил окну «{target.title}» команду закрытия."
        if confirm is None or not confirm(f"Принудительно завершить процесс окна «{target.title}»? Несохранённые данные могут быть потеряны."):
            return True, f"Окну «{target.title}» отправлена обычная команда закрытия; принудительное завершение отменено."
        if pid:
            return _force_terminate_pid(pid)
        return False, "Окно закрывается, но PID процесса определить не удалось."
    except Exception as exc:
        return False, f"Ошибка закрытия окна: {exc}"


def _close_process(name: str = "", pid: int | None = None, confirm: Callable[[str], bool] | None = None) -> tuple[bool, str]:
    try:
        import psutil
    except Exception:
        return False, "Для управления процессами установите psutil."
    try:
        if pid is not None:
            process = psutil.Process(int(pid))
        else:
            target = str(name).strip().lower()
            if not target:
                return False, "Не указано имя процесса."
            if target in _PROTECTED_PROCESSES:
                return False, "Отказ: завершение системного процесса запрещено."
            process = next((item for item in psutil.process_iter(["name"]) if (item.info.get("name") or "").lower() == target), None)
            if process is None:
                return False, f"Процесс {target} не найден."
        process_name = process.name()
        if process_name.lower() in _PROTECTED_PROCESSES:
            return False, "Отказ: завершение системного процесса запрещено."
        if confirm is None or not confirm(f"Принудительно завершить процесс {process_name} (PID {process.pid})? Несохранённые данные могут быть потеряны."):
            return False, "Принудительное завершение процесса отменено."
        return _force_terminate_pid(int(process.pid))
    except Exception as exc:
        return False, f"Не удалось завершить процесс: {exc}"


def _save_screenshot(path: str | None = None) -> tuple[bool, str]:
    pg = _pg()
    if pg is None:
        return False, "Скриншот недоступен: PyAutoGUI не установлен."
    try:
        if path:
            destination = Path(path).expanduser()
            destination.parent.mkdir(parents=True, exist_ok=True)
        else:
            folder = Path(os.getenv("LOCALAPPDATA", str(Path.home()))) / "NeuroJarvisOS" / "screenshots"
            folder.mkdir(parents=True, exist_ok=True)
            destination = folder / f"screenshot_{time.strftime('%Y%m%d_%H%M%S')}.png"
        pg.screenshot().save(str(destination))
        return True, f"Скриншот сохранён: {destination}"
    except Exception as exc:
        return False, f"Не удалось сделать скриншот: {exc}"


# ============================================================
# Fast command interception (no LLM latency)
# ============================================================


def _clean_command_text(text: str) -> str:
    value = str(text).casefold().strip()
    value = re.sub(r"^(?:эй\s+)?(?:нейро\s*)?(?:джарвис|jarvis)[,\s!.-]*", "", value)
    value = re.sub(r"[\s!?.;,]+$", "", value)
    return re.sub(r"\s+", " ", value).strip()


def is_fast_command_candidate(text: str) -> bool:
    """Return whether a phrase is a deterministic desktop/browser command.

    This cheap classifier is safe to call on the GUI thread.  The actual
    operation is always run by FastCommandWorker in a background QThread.
    """
    clean = _clean_command_text(text)
    if not clean:
        return False
    exact = {
        "пауза", "стоп", "останови", "останови видео", "поставь на паузу",
        "пауза видео", "продолжи", "продолжай", "плей", "play",
        "сними с паузы", "включи воспроизведение", "на весь экран",
        "сделай на весь экран", "разверни видео", "выйди из полного экрана",
        "закрой полноэкранный режим", "верни обычный экран", "громче",
        "тише", "сделай громче", "сделай тише", "увеличь громкость",
        "уменьши громкость", "прибавь звук", "убавь звук", "выключи звук",
        "включи звук", "mute", "unmute", "открой хром", "запусти хром",
        "открой chrome", "запусти chrome", "открой браузер", "запусти браузер",
        "открой гугл", "открой google", "зайди в гугл", "зайди в google",
        "открой ютуб", "зайди в ютуб", "открой youtube", "зайди в youtube",
        "включи ютуб", "закрой вкладку", "закрой таб", "закрой окно",
        "закрой активное окно", "закрой браузер", "закрой хром",
        "сверни все окна", "свернуть все окна", "сверни окна",
        "покажи рабочий стол", "переключи окно", "следующее окно",
        "переключись на другое окно", "заблокируй компьютер",
        "заблокируй экран", "заблокируй пк", "блокировка",
        "отмени выключение", "отмени перезагрузку", "сделай скриншот", "снимок экрана", "скриншот",
    }
    if clean in exact:
        return True
    patterns = (
        r"(?:открой\s+сайт|открой\s+страницу|зайди\s+на|перейди\s+на)\s+.+",
        r"(?:открой|покажи)\s+(?:папку|директорию)\s+.+",
        r"(?:закрой|закрыть)\s+(?:окно|приложение|программу)\s+.+",
        r"(?:открой|запусти|включи)\s+.+",
        r"(?:найди\s+и\s+запусти|найди\s+видео|найди\s+фильм|посмотри)\s+.+",
        r"(?:перемотай|отмотай|перемотка).*\d+(?:[.,]\d+)?\s*(?:секунд\w*|сек\.?|минут\w*|мин\.?|час\w*)",
        r"(?:сделай\s+)?(?:видео|плеер)\s+(?:громче|тише)",
        r"(?:открой\s+)?(?:проводник|блокнот|калькулятор|диспетчер задач|steam|стим|telegram|телеграм|discord|дискорд|cs2|дота 2)",
    )
    return any(re.fullmatch(pattern, clean) for pattern in patterns)


def _open_site_command(name: str) -> str:
    site_name = re.sub(r"\s+", " ", name.strip().strip('"\'«»'))
    if not site_name:
        return "Укажите название сайта."
    known = KNOWN_SITES.get(site_name.casefold())
    if known:
        return f"Открываю {site_name}." if open_in_chrome(known) else f"Не удалось открыть {site_name}."
    if re.fullmatch(r"(?:[a-zа-яё0-9-]+\.)+[a-zа-яё]{2,}(?:/[^\s]*)?", site_name, flags=re.IGNORECASE):
        return f"Открываю {site_name}." if open_in_chrome(site_name) else f"Не удалось открыть {site_name}."

    try:
        resolved = _BROWSER.run(lambda page, ctx: _open_site_by_name(page, site_name), timeout=35)
    except Exception as exc:
        log.info("Direct site lookup unavailable for %r: %s", site_name, exc)
        resolved = False
    if resolved:
        return f"Открыл первый подходящий результат поиска для сайта «{site_name}»."

    # Visible search fallback. Verification pages are never bypassed.
    search_url = _build_url("html.duckduckgo.com", "/html/", {"q": f"{site_name} официальный сайт"})
    return (
        f"Не удалось автоматически выбрать сайт «{site_name}». Открыл результаты обычного поиска."
        if open_in_chrome(search_url)
        else f"Не удалось открыть сайт или страницу поиска «{site_name}»."
    )


def _run_video_command(query: str, fullscreen: bool = True) -> str:
    title = query.strip()
    if not title:
        title = "популярные фильмы"
    try:
        ok = _BROWSER.run(
            lambda page, context: _do_watch(page, context, title, None, None, fullscreen),
            timeout=90,
        )
    except Exception as exc:
        log.warning("Video automation failed for %r: %s", title, exc, exc_info=True)
        ok = False
    if ok:
        return f"Открыл страницу видео по запросу «{title}» и отправил команду запуска плееру."
    # Keep a visible, ordinary search open as a useful fallback.
    fallback = _build_url("www.youtube.com", "/results", {"search_query": title})
    if open_in_chrome(fallback):
        return f"Не удалось автоматически запустить видео «{title}». Открыл результаты YouTube; проверку сайта нужно пройти самостоятельно, если она появится."
    return f"Не удалось запустить видео «{title}»: браузер недоступен."


def _exit_fullscreen_command():
    def command(page, context):
        try:
            return bool(page.evaluate("() => { if (!document.fullscreenElement || !document.exitFullscreen) return false; document.exitFullscreen(); return true; }"))
        except Exception:
            return False
    return command


def execute_fast_command(text: str) -> str | None:
    """Execute a supported Russian desktop/browser command without an LLM call.

    This function performs blocking work and must be called from a worker,
    never directly from the Qt GUI thread.
    """
    clean = _clean_command_text(text)
    if not clean:
        return None
    try:
        if clean in {"сверни все окна", "свернуть все окна", "сверни окна", "покажи рабочий стол"}:
            pg = _pg()
            if pg is None:
                return "Не удалось свернуть окна: PyAutoGUI недоступен."
            pg.hotkey("win", "d")
            return "Сворачиваю все окна."

        if clean in {"переключи окно", "следующее окно", "переключись на другое окно"}:
            pg = _pg()
            if pg is None:
                return "Не удалось переключить окно: PyAutoGUI недоступен."
            pg.hotkey("alt", "tab")
            return "Переключаю активное окно."

        if clean in {"отмени выключение", "отмени перезагрузку"}:
            ok, message = _execute_one_step({"do": "cancel_shutdown"})
            return message

        if clean in {"сделай скриншот", "снимок экрана", "скриншот"}:
            ok, message = _save_screenshot()
            return message

        if clean in {"заблокируй компьютер", "заблокируй экран", "заблокируй пк", "блокировка"}:
            pg = _pg()
            if pg is None:
                return "Не удалось заблокировать Windows: PyAutoGUI недоступен."
            pg.hotkey("win", "l")
            return "Блокирую компьютер."

        if clean in {"закрой вкладку", "закрой таб"}:
            result = _BROWSER.run_if_running(_make_close_tab_cmd(), timeout=4)
            if result:
                return "Закрываю текущую вкладку."
            pg = _pg()
            if pg is None:
                return "Не удалось закрыть вкладку: браузерный сеанс и PyAutoGUI недоступны."
            pg.hotkey("ctrl", "w")
            return "Отправлена команда закрытия текущей вкладки."

        if clean in {"закрой браузер", "закрой хром"}:
            ok, message = _close_window("Chrome")
            return message if ok else f"Не удалось закрыть браузер: {message}"

        if clean in {"закрой окно", "закрой активное окно"}:
            return _close_window()[1]

        close_target = re.fullmatch(r"(?:закрой|закрыть)\s+(?:окно|приложение|программу)\s+(.+)", clean)
        if close_target:
            target_name = close_target.group(1).strip().strip('"\'«»')
            return _close_window(target_name)[1]

        if clean in {"пауза", "стоп", "останови", "останови видео", "поставь на паузу", "пауза видео"}:
            result = _BROWSER.run_if_running(_make_pause_cmd(), timeout=5)
            if result:
                return "Видео поставлено на паузу."
            pg = _pg()
            if pg is None:
                return "Не удалось поставить видео на паузу: плеер и PyAutoGUI недоступны."
            if not _focus_and_maximize_chrome(True):
                return "Не найдено активное окно браузера с видео."
            pg.press("k")
            return "Команда паузы отправлена видеоплееру."

        if clean in {"продолжи", "продолжай", "плей", "play", "сними с паузы", "включи воспроизведение"}:
            result = _BROWSER.run_if_running(_make_play_cmd(), timeout=5)
            if result:
                return "Воспроизведение продолжено."
            pg = _pg()
            if pg is None:
                return "Не удалось продолжить видео: плеер и PyAutoGUI недоступны."
            if not _focus_and_maximize_chrome(True):
                return "Не найдено активное окно браузера с видео."
            pg.press("k")
            return "Команда воспроизведения отправлена видеоплееру."

        if clean in {"на весь экран", "сделай на весь экран", "разверни видео"}:
            result = _BROWSER.run_if_running(_make_fullscreen_cmd(), timeout=5)
            if result:
                return "Видео развёрнуто на весь экран."
            pg = _pg()
            if pg is None:
                return "Не удалось развернуть видео: плеер и PyAutoGUI недоступны."
            if not _focus_and_maximize_chrome(True):
                return "Не найдено активное окно браузера с видео."
            pg.press("f")
            return "Команда полного экрана отправлена видеоплееру."

        if clean in {"выйди из полного экрана", "закрой полноэкранный режим", "верни обычный экран"}:
            result = _BROWSER.run_if_running(_exit_fullscreen_command(), timeout=4)
            if result:
                return "Вышел из полноэкранного режима."
            pg = _pg()
            if pg is not None:
                pg.press("esc")
                return "Отправлена команда выхода из полного экрана."
            return "Не удалось выйти из полного экрана: браузерный плеер недоступен."

        volume_video = any(word in clean for word in ("видео", "плеер"))
        if clean in {"громче", "сделай громче", "увеличь громкость", "прибавь звук", "прибавь громкость"} or re.fullmatch(r"(?:сделай\s+)?(?:видео|плеер\s+)?громче(?:\s+на\s+\d+)?", clean):
            if volume_video:
                result = _BROWSER.run_if_running(_make_player_volume_cmd("up", 5), timeout=4)
                return "Громкость видеоплеера увеличена." if result else "Видеоплеер недоступен для изменения громкости."
            return "Увеличиваю системную громкость." if _volume_system("up", 5) else "Не удалось изменить громкость: PyAutoGUI недоступен."
        if clean in {"тише", "сделай тише", "уменьши громкость", "убавь звук", "убавь громкость"} or re.fullmatch(r"(?:сделай\s+)?(?:видео|плеер\s+)?тише(?:\s+на\s+\d+)?", clean):
            if volume_video:
                result = _BROWSER.run_if_running(_make_player_volume_cmd("down", 5), timeout=4)
                return "Громкость видеоплеера уменьшена." if result else "Видеоплеер недоступен для изменения громкости."
            return "Уменьшаю системную громкость." if _volume_system("down", 5) else "Не удалось изменить громкость: PyAutoGUI недоступен."
        if clean in {"выключи звук видео", "выключи звук плеера", "mute видео", "mute плеер"}:
            result = _BROWSER.run_if_running(_make_player_volume_cmd("mute", 1), timeout=4)
            return "Звук видеоплеера выключен." if result else "Видеоплеер недоступен для выключения звука."
        if clean in {"включи звук видео", "включи звук плеера", "unmute видео", "unmute плеер"}:
            result = _BROWSER.run_if_running(_make_player_volume_cmd("unmute", 1), timeout=4)
            return "Звук видеоплеера включён." if result else "Видеоплеер недоступен для включения звука."
        if clean in {"выключи звук", "мут", "mute"}:
            return "Выключаю звук." if _volume_system("mute", 1) else "Не удалось выключить звук: PyAutoGUI недоступен."
        if clean in {"включи звук", "unmute"}:
            return "Включаю звук." if _volume_system("unmute", 1) else "Не удалось включить звук: PyAutoGUI недоступен."

        seek_match = re.search(
            r"(?:перемотай|отмотай|перемотка).*?(\d+(?:[.,]\d+)?)\s*(секунд\w*|сек\.?|минут\w*|мин\.?|час\w*)",
            clean,
        )
        if seek_match:
            amount = float(seek_match.group(1).replace(",", "."))
            unit = seek_match.group(2)
            seconds = int(amount * (3600 if unit.startswith("час") else 60 if unit.startswith("мин") else 1))
            if any(word in clean for word in ("назад", "обратно", "отмотай")):
                seconds = -seconds
            ok, message = _execute_one_step({"do": "seek", "seconds": seconds})
            return message if ok else f"Перемотка не выполнена: {message}"

        # Folder requests are explicit and resolved without treating them as website names.
        folder_match = re.fullmatch(r"(?:открой|покажи)\s+(?:папку|директорию)\s+(.+)", clean)
        if folder_match:
            requested_path = folder_match.group(1).strip().strip('"\'«»')
            special_folders = {
                "загрузки": Path.home() / "Downloads",
                "документы": Path.home() / "Documents",
                "рабочий стол": Path.home() / "Desktop",
                "изображения": Path.home() / "Pictures",
                "видео": Path.home() / "Videos",
                "музыка": Path.home() / "Music",
            }
            target_path = special_folders.get(requested_path.casefold(), Path(os.path.expandvars(requested_path)).expanduser())
            return _execute_one_step({"do": "open_folder", "path": str(target_path)})[1]

        # A known app alias wins over a generic "open" website interpretation.
        app_match = re.fullmatch(r"(?:открой|запусти|включи)\s+(.+)", clean)
        if app_match:
            requested = app_match.group(1).strip()
            requested = re.sub(r"^(?:приложение|программу|программу под названием)\s+", "", requested).strip()
            app_key = APP_ALIASES.get(requested, requested)
            is_explicit_site = clean.startswith(("открой сайт ", "открой страницу ", "зайди на ", "перейди на "))
            if not is_explicit_site and requested in APP_ALIASES:
                return _launch_app(requested)[1]
            if not is_explicit_site and requested in KNOWN_SITES:
                return _open_site_command(requested)
            if not is_explicit_site and ("фильм" in clean or "сериал" in clean or "видео" in clean or "кино" in clean):
                title = re.sub(r"^(?:включи|запусти|открой)\s+(?:(?:мне\s+)?(?:фильм|сериал|видео|кино)\s*)?", "", clean).strip()
                return _run_video_command(title)
            if is_explicit_site:
                name = re.sub(r"^(?:открой\s+сайт|открой\s+страницу|зайди\s+на|перейди\s+на)\s+(?:сайт\s+)?", "", clean)
                return _open_site_command(name)
            if re.fullmatch(r"(?:[a-zа-яё0-9-]+\.)+[a-zа-яё]{2,}(?:/[^\s]*)?", requested, flags=re.IGNORECASE):
                return _open_site_command(requested)
            if clean.startswith("запусти ") or clean.startswith("включи "):
                return _launch_app(requested)[1]
            # "Открой <название>" with no app match is treated as a named site.
            return _open_site_command(requested)

        if clean.startswith(("найди и запусти ", "найди видео ", "найди фильм ", "посмотри ")):
            title = re.sub(r"^(?:найди\s+и\s+запусти|найди\s+видео|найди\s+фильм|посмотри)\s+", "", clean)
            return _run_video_command(title)

        site_match = re.fullmatch(r"(?:зайди\s+(?:в|на)|перейди\s+(?:в|на))\s+(?:сайт\s+)?(.+)", clean)
        if site_match:
            name = site_match.group(1).strip()
            if name in APP_ALIASES:
                return _launch_app(name)[1]
            return _open_site_command(name)

        return None
    except Exception as exc:
        log.exception("Fast command failed")
        return f"Не удалось выполнить команду: {exc}"


# ============================================================
# Step executor
# ============================================================


_EXECUTION_LOCK = threading.Lock()


def _pyautogui_seek(pg, screen_w: int, screen_h: int, seconds: int) -> bool:
    try:
        presses = max(1, min(240, abs(int(seconds)) // 5))
        key = "right" if seconds > 0 else "left"
        # Do not click the centre of the video: it toggles pause on most players.
        for _ in range(presses):
            pg.press(key)
            time.sleep(0.025)
        return True
    except Exception:
        log.exception("Keyboard seek fallback failed")
        return False


def _volume_system(direction: str, amount: int) -> bool:
    pg = _pg()
    if pg is None:
        return False
    if direction == "mute":
        pg.press("volumemute")
        return True
    if direction == "unmute":
        # The Windows volume-up media key also clears the muted state.
        pg.press("volumeup")
        return True
    key = "volumeup" if direction == "up" else "volumedown"
    for _ in range(max(0, min(20, amount))):
        pg.press(key)
    return True


def _execute_one_step(
    step: dict[str, Any],
    confirmation_callback: Callable[[str], bool] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[bool, str]:
    act = str(step.get("do", step.get("tool", ""))).strip().lower()
    confirm = confirmation_callback

    try:
        if act == "watch_smart":
            query = str(step.get("query", "")).strip()
            if not query:
                return False, "Не задано название видео."
            ok = _smart_browser_watch(
                query,
                season=int(step["season"]) if step.get("season") is not None else None,
                episode=int(step["episode"]) if step.get("episode") is not None else None,
                fullscreen=bool(step.get("fullscreen", True)),
            )
            return ok, "Страница видео открыта; плеер запущен." if ok else "Видео не удалось автоматически запустить. Открыл резервный поиск; при проверке сайта потребуется действие пользователя."

        if act == "wait":
            seconds = max(0.0, min(25.0, float(step.get("sec", step.get("seconds", 1.5)))))
            if cancel_event is not None:
                if cancel_event.wait(seconds):
                    return False, "План действий отменён при ожидании."
            else:
                time.sleep(seconds)
            return True, f"Пауза {seconds:g} сек. завершена."

        if act == "open_url":
            url = _validate_http_url(str(step.get("url", "")))
            ok = open_in_chrome(url)
            if ok:
                time.sleep(0.6)
                _focus_and_maximize_chrome(False)
            return ok, f"Открываю {url}." if ok else f"Не удалось открыть {url}."

        if act == "open_site":
            name = str(step.get("name", "")).strip()
            low = name.casefold()
            if low in KNOWN_SITES:
                url = KNOWN_SITES[low]
            elif re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}(?:/[^\s]*)?", name, flags=re.IGNORECASE):
                url = _validate_http_url(name)
            else:
                try:
                    resolved = _BROWSER.run(lambda page, ctx: _open_site_by_name(page, name), timeout=30)
                except Exception:
                    resolved = False
                if resolved:
                    return True, f"Открыл страницу сайта, найденную по названию «{name}»."
                url = _build_url("www.google.com", "/search", {"q": f"{name} официальный сайт"})
            ok = open_in_chrome(url)
            if ok:
                time.sleep(0.6)
                _focus_and_maximize_chrome(False)
            return ok, f"Открыл страницу поиска сайта «{name}»." if ok else f"Не удалось открыть сайт «{name}»."

        if act == "open_app":
            return _launch_app(str(step.get("name", "")))

        if act == "open_folder":
            path = Path(str(step.get("path", ""))).expanduser()
            if not path.exists() or not path.is_dir():
                return False, f"Папка не найдена: {path}"
            os.startfile(str(path))  # type: ignore[attr-defined]
            return True, f"Открываю папку {path}."

        if act in {"search_web", "search_google", "search_kinopoisk", "search_youtube"}:
            query = str(step.get("query", "")).strip()
            if not query:
                return False, "Пустой поисковый запрос."
            if act == "search_youtube":
                url = _build_url("www.youtube.com", "/results", {"search_query": query})
            elif act == "search_kinopoisk":
                url = _build_url("www.kinopoisk.ru", "/index.php", {"kp_query": query})
            elif act == "search_web":
                url = _build_url("html.duckduckgo.com", "/html/", {"q": query})
            else:
                url = _build_url("www.google.com", "/search", {"q": query})
            ok = open_in_chrome(url)
            if ok:
                time.sleep(0.5)
                _focus_and_maximize_chrome(False)
            return ok, f"Открываю результаты поиска: {query}." if ok else "Не удалось открыть поиск."

        if act == "search_youtube_play":
            query = str(step.get("query", "")).strip()
            if not query:
                return False, "Пустой запрос YouTube."
            try:
                ok = _BROWSER.run(lambda page, ctx: _do_watch(page, ctx, query + " youtube", None, None, True), timeout=80)
            except Exception:
                ok = False
            if not ok:
                open_in_chrome(_build_url("www.youtube.com", "/results", {"search_query": query}))
            return bool(ok), "Открыл и запустил найденное видео." if ok else "Открыл поиск YouTube; выберите видео вручную."

        if act == "seek" or act == "seek_minutes":
            seconds = int(float(step.get("seconds", 0))) if act == "seek" else int(float(step.get("minutes", 0)) * 60)
            result = _BROWSER.run_if_running(_make_seek_cmd(seconds), timeout=8)
            if result:
                return True, f"Видео перемотано на {abs(seconds)} сек."
            pg = _pg()
            if pg is None:
                return False, "Нет доступного способа перемотки: браузерный плеер и PyAutoGUI недоступны."
            _focus_and_maximize_chrome(True)
            ok = _pyautogui_seek(pg, *pg.size(), seconds)
            return ok, "Перематываю видео с клавиатуры." if ok else "Не удалось перемотать видео."

        if act in {"pause", "play", "fullscreen"}:
            function = {"pause": _make_pause_cmd, "play": _make_play_cmd, "fullscreen": _make_fullscreen_cmd}[act]
            result = _BROWSER.run_if_running(function(), timeout=8)
            if result:
                return True, {"pause": "Видео поставлено на паузу.", "play": "Воспроизведение продолжено.", "fullscreen": "Видео развёрнуто на весь экран."}[act]
            pg = _pg()
            if pg is None:
                return False, "Не найден плеер и PyAutoGUI недоступен."
            _focus_and_maximize_chrome(True)
            pg.press({"pause": "k", "play": "k", "fullscreen": "f"}[act])
            return True, {"pause": "Отправлена команда паузы плееру.", "play": "Отправлена команда воспроизведения плееру.", "fullscreen": "Отправлена команда полного экрана."}[act]

        if act == "close_tab":
            result = _BROWSER.run_if_running(lambda page, ctx: (page.close() or True), timeout=5)
            if not result:
                pg = _pg()
                if pg is None:
                    return False, "Не удалось закрыть вкладку: браузер и PyAutoGUI недоступны."
                _focus_and_maximize_chrome(False)
                pg.hotkey("ctrl", "w")
            return True, "Закрываю текущую вкладку."

        if act in {"close_window", "close_app"}:
            name = str(step.get("name", "")) if act == "close_app" else str(step.get("name", ""))
            return _close_window(name, bool(step.get("force", False)), confirm)

        if act == "close_process":
            pid = int(step["pid"]) if step.get("pid") is not None else None
            return _close_process(str(step.get("name", "")), pid, confirm)

        if act == "click_rel":
            pg = _pg()
            if pg is None:
                return False, "PyAutoGUI недоступен: клик не выполнен."
            width, height = pg.size()
            x = max(0.0, min(1.0, float(step.get("x", 0.5))))
            y = max(0.0, min(1.0, float(step.get("y", 0.5))))
            pg.click(int(width * x), int(height * y))
            return True, "Клик выполнен."

        if act == "type":
            text = str(step.get("text", ""))
            ok = _type_unicode_text(text)
            return ok, "Текст введён." if ok else "Не удалось вставить текст."

        if act == "press":
            pg = _pg()
            if pg is None:
                return False, "PyAutoGUI недоступен: клавиша не нажата."
            key = str(step.get("key", "")).lower()
            if key in {"space", "f", "k", "j", "l", "left", "right"}:
                _focus_and_maximize_chrome(True)
            pg.press(key)
            return True, f"Нажата клавиша {key}."

        if act == "hotkey":
            pg = _pg()
            keys = step.get("keys", [])
            if pg is None or not isinstance(keys, list) or not keys:
                return False, "Горячая клавиша не выполнена: проверьте PyAutoGUI и список keys."
            pg.hotkey(*[str(key).lower() for key in keys])
            return True, "Горячая клавиша выполнена."

        if act == "scroll":
            pg = _pg()
            if pg is None:
                return False, "PyAutoGUI недоступен: прокрутка не выполнена."
            pg.scroll(int(step.get("amount", -500)))
            return True, "Прокрутка выполнена."

        if act == "volume":
            direction = str(step.get("direction", "up")).lower()
            amount = int(step.get("amount", 5))
            target = str(step.get("target", "system")).lower()
            if target == "video":
                result = _BROWSER.run_if_running(_make_player_volume_cmd(direction, amount), timeout=8)
                return (True, "Громкость видеоплеера изменена.") if result else (False, "Видеоплеер недоступен: громкость не изменена.")
            ok = _volume_system(direction, amount)
            return ok, "Системная громкость изменена." if ok else "Не удалось изменить громкость."

        if act == "screenshot":
            return _save_screenshot(str(step["path"]) if step.get("path") else None)

        if act == "switch_window":
            pg = _pg()
            if pg is None: return False, "PyAutoGUI недоступен."
            pg.hotkey("alt", "tab")
            return True, "Переключаю активное окно."

        if act == "minimize_all":
            pg = _pg()
            if pg is None: return False, "PyAutoGUI недоступен."
            pg.hotkey("win", "d")
            return True, "Сворачиваю все окна."

        if act == "lock_pc":
            pg = _pg()
            if pg is None: return False, "PyAutoGUI недоступен."
            pg.hotkey("win", "l")
            return True, "Блокирую компьютер."

        if act in {"shutdown", "restart"}:
            verb = "выключение" if act == "shutdown" else "перезагрузку"
            if confirm is None or not confirm(f"Подтвердите {verb} компьютера. Операция будет запланирована через 60 секунд."):
                return False, f"Команда на {verb} отменена."
            flag = "/s" if act == "shutdown" else "/r"
            subprocess.Popen(["shutdown.exe", flag, "/t", "60", "/c", "NeuroJarvis: подтверждённая команда пользователя"], shell=False)
            return True, f"{verb.capitalize()} запланировано через 60 секунд. Для отмены скажите «отмени выключение»."

        if act == "cancel_shutdown":
            subprocess.Popen(["shutdown.exe", "/a"], shell=False)
            return True, "Запланированное выключение или перезагрузка отменены."

        return False, f"Неизвестное действие: {act or '<пусто>'}."
    except Exception as exc:
        log.exception("Step execution failed: %s", step)
        return False, f"Ошибка шага «{act or 'unknown'}»: {exc}"


def _execute_step_list(
    steps: list[dict[str, Any]],
    on_result: Callable[[str], None] | None = None,
    confirmation_callback: Callable[[str], bool] | None = None,
    *, cancel_event: threading.Event | None = None,
) -> list[tuple[bool, str]]:
    results: list[tuple[bool, str]] = []
    stop_note = ""
    # Prevent plans from separate chat turns racing with each other.
    with _EXECUTION_LOCK:
        # Preserve a pending focus transition across explicit wait steps.
        # Otherwise a plan like open_app -> wait -> type could send text to
        # whichever window happened to be active before the app finished opening.
        focus_transition_pending = False
        for index, step in enumerate(steps, start=1):
            if cancel_event is not None and cancel_event.is_set():
                results.append((False, "План действий отменён пользователем при закрытии приложения."))
                stop_note = f"Остальные шаги остановлены; пропущено: {len(steps) - index + 1}."
                break
            if not isinstance(step, dict):
                results.append((False, f"Шаг {index}: формат не является объектом."))
                stop_note = f"Остальные шаги остановлены; пропущено: {len(steps) - index}."
                break
            current_action = str(step.get("do", step.get("tool", ""))).strip().lower()
            if current_action == "type" and focus_transition_pending:
                if cancel_event is not None:
                    if cancel_event.wait(1.0):
                        results.append((False, "План действий отменён до ввода текста."))
                        stop_note = f"Остальные шаги остановлены; пропущено: {len(steps) - index + 1}."
                        break
                else:
                    time.sleep(1.0)
            ok, message = _execute_one_step(step, confirmation_callback, cancel_event)
            results.append((ok, message))
            log.info("Action step %d/%d: %s — %s", index, len(steps), "OK" if ok else "FAILED", message)
            if not ok:
                remaining = len(steps) - index
                if remaining > 0:
                    stop_note = f"Остановил план после ошибки; пропущено последующих шагов: {remaining}."
                break
            if current_action in {"open_app", "open_site", "open_url"}:
                focus_transition_pending = True
            elif current_action == "type":
                focus_transition_pending = False
    success_count = sum(1 for ok, _ in results if ok)
    summary = f"План действий завершён: успешно {success_count} из {len(steps)} шагов. " + " ".join(message for _, message in results)
    if stop_note:
        summary += " " + stop_note
    if on_result:
        try:
            on_result(summary[:1800])
        except Exception:
            log.debug("Action result callback failed", exc_info=True)
    return results


# ============================================================
# Robust STEPS parser: balanced brackets, strings and nested arrays
# ============================================================


def _extract_json_after_marker(text: str, marker_end: int) -> tuple[str | None, int]:
    start = marker_end
    while start < len(text) and text[start].isspace():
        start += 1
    if text.startswith("```", start):
        fence_end = text.find("\n", start)
        if fence_end >= 0:
            start = fence_end + 1
            while start < len(text) and text[start].isspace():
                start += 1
    if start >= len(text) or text[start] not in "[{":
        return None, marker_end
    opening = text[start]
    closing = "]" if opening == "[" else "}"
    stack: list[str] = []
    quote: str | None = None
    escaped = False
    for position in range(start, len(text)):
        char = text[position]
        if quote is not None:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = None
            continue
        if char in ('"', "'"):
            quote = char
        elif char in "[{":
            stack.append("]" if char == "[" else "}")
        elif char in "]}":
            if not stack or stack[-1] != char:
                return None, marker_end
            stack.pop()
            if not stack:
                return text[start:position + 1], position + 1
    # Return the truncated tail so the conservative repairer can close only
    # missing final delimiters.  Validation still decides whether it is safe.
    return text[start:].strip(), len(text)


def _parse_steps_block(raw_block: str) -> list[dict[str, Any]] | None:
    raw = raw_block.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.IGNORECASE).strip()
    try:
        if repair_json is not None:
            parsed = repair_json(raw)
        else:
            parsed = json.loads(raw)
    except Exception:
        try:
            parsed = ast.literal_eval(raw)
        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
            return None
    if isinstance(parsed, dict):
        parsed = parsed.get("steps")
    if not isinstance(parsed, list) or not parsed or not all(isinstance(item, dict) for item in parsed):
        return None

    if ActionValidator is None:
        log.error("Action plan rejected: strict ActionValidator is unavailable; execution is disabled.")
        return None
    try:
        validator = ActionValidator()
        return validator.normalize(parsed)
    except Exception as exc:
        log.warning("Action plan validation rejected the plan: %s", exc)
        return None


def parse_and_execute_ai_actions(
    ai_response: str,
    on_result: Callable[[str], None] | None = None,
    confirmation_callback: Callable[[str], bool] | None = None,
) -> str:
    """Extract plans, validate them, enqueue execution, and return display text."""
    if not isinstance(ai_response, str):
        return str(ai_response)
    marker = re.compile(r"\[STEPS\s*:", re.IGNORECASE)
    matches: list[tuple[int, int, str]] = []
    for match in marker.finditer(ai_response):
        block, end = _extract_json_after_marker(ai_response, match.end())
        if block:
            matches.append((match.start(), end, block))

    cleaned_parts: list[str] = []
    cursor = 0
    invalid_count = 0
    for start, end, raw_block in matches:
        cleaned_parts.append(ai_response[cursor:start])
        steps = _parse_steps_block(raw_block)
        if steps:
            cancel_event = threading.Event()
            worker = threading.Thread(
                target=_run_tracked_action_plan,
                args=(steps, on_result, confirmation_callback, cancel_event),
                name="NeuroJarvis-ActionPlan",
                daemon=True,
            )
            with _ACTION_PLAN_LOCK:
                _ACTION_PLAN_THREADS[worker] = cancel_event
            worker.start()
        else:
            invalid_count += 1
            log.warning("Malformed or unsupported STEPS plan ignored")
        cursor = end
        # The model's external marker wraps the JSON value in one extra ']'.
        lookahead = cursor
        while lookahead < len(ai_response) and ai_response[lookahead].isspace():
            lookahead += 1
        if lookahead < len(ai_response) and ai_response[lookahead] == "]":
            cursor = lookahead + 1
    cleaned_parts.append(ai_response[cursor:])
    cleaned = "".join(cleaned_parts).strip()
    if invalid_count:
        cleaned = (cleaned + "\n\n" if cleaned else "") + "План действий не выполнен: формат команды некорректен или действие не разрешено."
    return cleaned
