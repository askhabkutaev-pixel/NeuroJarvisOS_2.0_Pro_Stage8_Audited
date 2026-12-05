"""Thread-owned Playwright session for optional browser integrations.

Playwright's synchronous objects are created, used and closed exclusively on
one dedicated thread. ``submit`` is non-blocking and returns a Future; callers
that need a synchronous result must use ``run`` from a worker thread.
Verification and authentication pages are intentionally left for the user.
"""
from __future__ import annotations

import logging
import queue
import tempfile
import threading
from concurrent.futures import Future, TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


class BrowserSession:
    def __init__(self, headless: bool = False, profile_dir: str | Path | None = None) -> None:
        self.headless = bool(headless)
        self._profile = Path(profile_dir).expanduser() if profile_dir else Path(
            tempfile.mkdtemp(prefix="neurojarvis-browser-")
        )
        self._profile.mkdir(parents=True, exist_ok=True)
        self._queue: queue.Queue[tuple[str, tuple[Any, ...], dict[str, Any], Future] | None] = queue.Queue()
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._lock = threading.RLock()
        self._thread: threading.Thread | None = None
        self._state = "stopped"
        self._startup_error: Exception | None = None

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def start(self, timeout: float = 35.0) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                thread = self._thread
            else:
                self._stop.clear()
                self._ready.clear()
                self._startup_error = None
                self._state = "starting"
                self._thread = threading.Thread(
                    target=self._worker, name="NeuroJarvis-BrowserSession", daemon=True
                )
                thread = self._thread
                thread.start()
        if not self._ready.wait(max(0.1, timeout)):
            raise TimeoutError("Playwright не запустился в отведённое время")
        if self.state != "ready":
            error = self._startup_error
            raise RuntimeError(f"Playwright недоступен: {error or self.state}")

    def submit(self, operation: str, *args: Any, **kwargs: Any) -> Future:
        if operation not in {"open", "status", "close_tab", "user_check"}:
            future: Future = Future()
            future.set_exception(ValueError("Операция браузера не разрешена"))
            return future
        try:
            self.start()
        except Exception as exc:
            future = Future()
            future.set_exception(exc)
            return future
        future = Future()
        self._queue.put((operation, args, kwargs, future))
        return future

    def run(self, operation: str, *args: Any, timeout: float = 30.0, **kwargs: Any) -> Any:
        """Blocking convenience method; call only from a worker thread."""
        future = self.submit(operation, *args, **kwargs)
        try:
            return future.result(timeout=max(0.1, timeout))
        except FutureTimeout as exc:
            future.cancel()
            raise TimeoutError(f"Операция браузера превысила лимит {timeout:g} сек.") from exc

    @staticmethod
    def _contains_verification_prompt(page) -> bool:
        try:
            text = page.locator("body").inner_text(timeout=2500).casefold()
        except Exception:
            return False
        return any(marker in text for marker in (
            "captcha", "verify you are human", "robot check", "подтвердите, что вы не робот",
            "sign in", "log in", "войдите в аккаунт", "авторизуйтесь",
        ))

    def _worker(self) -> None:
        playwright = None
        context = None
        page = None
        try:
            from playwright.sync_api import sync_playwright

            playwright = sync_playwright().start()
            context = playwright.chromium.launch_persistent_context(
                str(self._profile),
                headless=self.headless,
                no_viewport=not self.headless,
                locale="ru-RU",
                args=["--autoplay-policy=no-user-gesture-required", "--disable-notifications"],
            )
            pages = context.pages
            page = pages[-1] if pages else context.new_page()
            with self._lock:
                self._state = "ready"
            self._ready.set()

            while not self._stop.is_set():
                try:
                    item = self._queue.get(timeout=0.25)
                except queue.Empty:
                    continue
                if item is None:
                    break
                operation, args, kwargs, future = item
                if future.cancelled():
                    continue
                try:
                    if context is None or context.is_closed():
                        raise RuntimeError("Chromium context уже закрыт")
                    pages = context.pages
                    if operation == "open":
                        target = str(args[0] if args else kwargs.get("url", "")).strip()
                        if not target:
                            raise ValueError("Не указан URL")
                        if not target.lower().startswith(("https://", "http://")):
                            target = "https://" + target
                        page = page if page and not page.is_closed() else (pages[-1] if pages else context.new_page())
                        page.goto(target, wait_until="domcontentloaded", timeout=20000)
                        result = page.url
                    elif operation == "status":
                        page = page if page and not page.is_closed() else (pages[-1] if pages else context.new_page())
                        result = {"url": page.url, "title": page.title(), "tabs": len(context.pages)}
                    elif operation == "close_tab":
                        pages = context.pages
                        if len(pages) > 1:
                            target = page if page in pages else pages[-1]
                            target.close()
                            page = context.pages[-1]
                        result = {"tabs": len(context.pages)}
                    elif operation == "user_check":
                        page = page if page and not page.is_closed() else (pages[-1] if pages else context.new_page())
                        blocked = self._contains_verification_prompt(page)
                        result = {
                            "handoff_required": blocked,
                            "reason": "Проверьте страницу вручную: может потребоваться CAPTCHA или вход в аккаунт." if blocked else "",
                        }
                    else:
                        raise ValueError("Операция браузера не разрешена")
                    if not future.done():
                        future.set_result(result)
                except Exception as exc:
                    if not future.done():
                        future.set_exception(exc)
                    log.warning("Browser operation %s failed: %s", operation, exc, exc_info=True)
        except Exception as exc:
            self._startup_error = exc
            log.exception("Browser session could not start")
        finally:
            self._ready.set()
            with self._lock:
                self._state = "stopping"
            try:
                if context is not None:
                    context.close()
            except Exception:
                log.debug("Browser context already closed", exc_info=True)
            try:
                if playwright is not None:
                    playwright.stop()
            except Exception:
                log.debug("Playwright already stopped", exc_info=True)
            error = RuntimeError("Browser session stopped before the operation completed")
            while True:
                try:
                    item = self._queue.get_nowait()
                except queue.Empty:
                    break
                if item is not None:
                    future = item[3]
                    if not future.done():
                        future.set_exception(error)
            with self._lock:
                self._state = "stopped"

    def close(self, timeout: float = 10.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            self._queue.put(None)
            if thread is not threading.current_thread():
                thread.join(max(0.1, timeout))
        if thread and thread.is_alive():
            raise TimeoutError("Поток браузера не завершился в заданное время")
