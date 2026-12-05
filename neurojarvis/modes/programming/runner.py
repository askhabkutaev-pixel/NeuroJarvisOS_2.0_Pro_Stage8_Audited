from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from uuid import uuid4
from typing import Any, Protocol


@dataclass(slots=True, frozen=True)
class SandboxLimits:
    timeout_seconds: float = 6.0
    memory_mb: int = 128
    cpu_cores: float = 0.5
    max_output_bytes: int = 64 * 1024
    max_tests: int = 10
    image: str = "python:3.12-alpine"

    def validated(self) -> "SandboxLimits":
        return SandboxLimits(
            timeout_seconds=max(1.0, min(float(self.timeout_seconds), 20.0)),
            memory_mb=max(64, min(int(self.memory_mb), 512)),
            cpu_cores=max(0.1, min(float(self.cpu_cores), 1.0)),
            max_output_bytes=max(1024, min(int(self.max_output_bytes), 256 * 1024)),
            max_tests=max(1, min(int(self.max_tests), 20)),
            image=self.image.strip() or "python:3.12-alpine",
        )


class CodeRunner(Protocol):
    def run(self, code: str, test_cases: list[dict[str, Any]]) -> dict[str, Any]: ...


class SandboxUnavailable(RuntimeError):
    pass


_WRAPPER = r'''import contextlib, ctypes, errno, io, json, os, sys, time

def install_process_seccomp():
    machine = os.uname().machine.lower()
    if machine in ("x86_64", "amd64"):
        audit_arch = 0xC000003E  # AUDIT_ARCH_X86_64
        base_blocked = (56, 57, 58, 59, 322, 435, 425, 426, 427)
        # x32 ABI adds __X32_SYSCALL_BIT. Block the same process/io_uring calls
        # there too, rather than filtering only the native x86_64 syscall numbers.
        blocked = base_blocked + tuple(0x40000000 | number for number in base_blocked)
    elif machine in ("aarch64", "arm64"):
        audit_arch = 0xC00000B7  # AUDIT_ARCH_AARCH64
        blocked = (220, 221, 281, 435, 425, 426, 427)  # clone, execve, execveat, clone3, io_uring
    else:
        raise RuntimeError("Unsupported container CPU architecture for process restrictions")

    class SockFilter(ctypes.Structure):
        _fields_ = [("code", ctypes.c_ushort), ("jt", ctypes.c_ubyte), ("jf", ctypes.c_ubyte), ("k", ctypes.c_uint32)]

    class SockFprog(ctypes.Structure):
        _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.POINTER(SockFilter))]

    instructions = [
        SockFilter(0x20, 0, 0, 4),  # seccomp_data.arch
        SockFilter(0x15, 1, 0, audit_arch),  # allow only the architecture we audited
        SockFilter(0x06, 0, 0, 0x80000000),  # SECCOMP_RET_KILL_PROCESS for any other ABI
        SockFilter(0x20, 0, 0, 0),  # seccomp_data.nr
    ]
    for syscall_number in blocked:
        instructions.append(SockFilter(0x15, 0, 1, syscall_number))  # BPF_JMP | BPF_JEQ | BPF_K
        instructions.append(SockFilter(0x06, 0, 0, 0x00050000 | errno.EPERM))  # BPF_RET | SECCOMP_RET_ERRNO
    instructions.append(SockFilter(0x06, 0, 0, 0x7fff0000))  # SECCOMP_RET_ALLOW
    array_type = SockFilter * len(instructions)
    filters = array_type(*instructions)
    program = SockFprog(len(instructions), filters)
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise OSError(ctypes.get_errno(), "PR_SET_NO_NEW_PRIVS failed")
    if libc.prctl(22, 2, ctypes.byref(program), 0, 0) != 0:  # PR_SET_SECCOMP / FILTER
        raise OSError(ctypes.get_errno(), "Could not install seccomp process restrictions")

try:
    install_process_seccomp()
except Exception as exc:
    sys.__stderr__.write("__NEUROJARVIS_SECURITY_ERROR__" + str(exc) + "\n")
    sys.__stderr__.flush()
    raise SystemExit(70)

payload = json.loads(sys.stdin.read())
source = payload["code"]
results = []
class OutputLimitExceeded(RuntimeError):
    pass
class LimitedStringIO(io.StringIO):
    def write(self, value):
        value = str(value)
        remaining = max(0, 8192 - len(self.getvalue()))
        if len(value) > remaining:
            if remaining:
                super().write(value[:remaining])
            raise OutputLimitExceeded("Output limit exceeded (8 KiB per stream/test).")
        return super().write(value)
for case in payload["tests"]:
    out, err = LimitedStringIO(), LimitedStringIO()
    original_stdin = sys.stdin
    started = time.monotonic()
    error = ""
    try:
        sys.stdin = io.StringIO(case.get("stdin", ""))
        namespace = {"__name__": "__main__"}
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            exec(compile(source, "<student_code>", "exec"), namespace, namespace)
        actual = out.getvalue()
        expected = case.get("expected_stdout", "")
        normalize = lambda value: value.replace("\r\n", "\n")
        status = "passed" if normalize(actual) == normalize(expected) else "failed"
        if status == "failed":
            error = "Вывод программы отличается от ожидаемого."
    except BaseException as exc:
        actual = out.getvalue()
        status = "error"
        error = f"{type(exc).__name__}: {exc}"
    finally:
        sys.stdin = original_stdin
    results.append({
        "id": case["id"], "name": case["name"], "status": status,
        "expected": case.get("expected_stdout", ""), "actual": actual,
        "error": error, "stderr": err.getvalue(),
        "duration_ms": int((time.monotonic() - started) * 1000),
    })
report = {"results": results}
sys.__stderr__.write("\n__NEUROJARVIS_RESULT__" + json.dumps(report, ensure_ascii=False) + "\n")
sys.__stderr__.flush()
'''


class DockerSandboxRunner:
    """Runs learner code in a local Docker container with no host mounts or network.

    No subprocess fallback exists. Docker isolation is a defense-in-depth boundary, not a
    formal proof against kernel/container-runtime vulnerabilities.
    """

    def __init__(self, limits: SandboxLimits | None = None, docker_path: str | None = None) -> None:
        self.limits = (limits or SandboxLimits()).validated()
        self.docker_path = docker_path or shutil.which("docker")

    def availability(self) -> tuple[bool, str]:
        if not self.docker_path:
            return False, "Docker CLI не найден. Установите Docker Desktop с Linux container engine."
        try:
            result = subprocess.run(
                [self.docker_path, "image", "inspect", self.limits.image],
                capture_output=True, text=True, timeout=6, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, f"Не удалось проверить Docker: {exc}"
        if result.returncode != 0:
            details = (result.stderr or result.stdout or "").lower()
            if any(marker in details for marker in ("cannot connect", "error during connect", "daemon is not running", "is the docker daemon running")):
                return False, "Docker Engine недоступен. Запустите Docker Desktop и включите Linux containers."
            return False, f"Образ {self.limits.image} отсутствует локально. Сначала загрузите его в Docker."
        return True, "Docker sandbox доступна; сеть отключена, host mounts отсутствуют."

    def run(self, code: str, test_cases: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(code, str) or not code.strip():
            return {"status": "error", "error": "Код пустой.", "tests": [], "sandbox": "docker"}
        if len(code.encode("utf-8")) > 32_000:
            return {"status": "error", "error": "Размер решения превышает 32 КБ.", "tests": [], "sandbox": "docker"}
        if not isinstance(test_cases, list) or not test_cases:
            return {"status": "error", "error": "Для проверки нужны тестовые примеры.", "tests": [], "sandbox": "docker"}
        if len(test_cases) > self.limits.max_tests:
            return {"status": "error", "error": f"Разрешено не более {self.limits.max_tests} тестов.", "tests": [], "sandbox": "docker"}
        available, reason = self.availability()
        if not available:
            raise SandboxUnavailable(reason)

        normalized_tests = []
        for index, case in enumerate(test_cases):
            if not isinstance(case, dict):
                raise ValueError(f"Test case {index} must be an object")
            normalized_tests.append({
                "id": str(case.get("id", index + 1))[:80],
                "name": str(case.get("name", f"Тест {index + 1}"))[:160],
                "stdin": str(case.get("stdin", ""))[:8000],
                "expected_stdout": str(case.get("expected_stdout", ""))[:8000],
            })
        payload = json.dumps({"code": code, "tests": normalized_tests}, ensure_ascii=False).encode("utf-8")
        container_name = f"neurojarvis-code-{uuid4().hex[:16]}"
        args = [
            self.docker_path, "run", "--rm", "--pull=never", "--interactive",
            "--name", container_name,
            "--network=none", "--read-only", "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true", "--pids-limit=32",
            f"--memory={self.limits.memory_mb}m", f"--memory-swap={self.limits.memory_mb}m",
            f"--cpus={self.limits.cpu_cores}", "--user=65534:65534",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
            "--env=PYTHONDONTWRITEBYTECODE=1", "--env=PYTHONUNBUFFERED=1",
            self.limits.image, "python", "-I", "-c", _WRAPPER,
        ]
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                shell=False,
            )
        except OSError as exc:
            raise SandboxUnavailable(f"Не удалось запустить Docker CLI: {exc}") from exc

        buffers: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
        output_lock = threading.Lock()
        output_size = 0
        output_limit_hit = threading.Event()
        stop_readers = threading.Event()

        def reader(pipe, key: str) -> None:
            nonlocal output_size
            try:
                while not stop_readers.is_set():
                    chunk = pipe.read(4096)
                    if not chunk:
                        break
                    with output_lock:
                        remaining = self.limits.max_output_bytes - output_size
                        if remaining > 0:
                            accepted = chunk[:remaining]
                            buffers[key].extend(accepted)
                            output_size += len(accepted)
                        if len(chunk) > remaining:
                            output_limit_hit.set()
            except (OSError, ValueError):
                return

        def writer() -> None:
            try:
                if process.stdin:
                    process.stdin.write(payload)
                    process.stdin.flush()
                    process.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

        readers = [
            threading.Thread(target=reader, args=(process.stdout, "stdout"), daemon=True),
            threading.Thread(target=reader, args=(process.stderr, "stderr"), daemon=True),
        ]
        for thread in readers:
            thread.start()
        writer_thread = threading.Thread(target=writer, daemon=True)
        writer_thread.start()

        timed_out = False
        try:
            deadline = started + self.limits.timeout_seconds
            while process.poll() is None:
                if output_limit_hit.is_set():
                    process.kill()
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    process.kill()
                    break
                time.sleep(0.025)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired as exc:
                    self._remove_container(container_name)
                    raise SandboxUnavailable("Docker CLI не завершился после остановки контейнера.") from exc
        finally:
            stop_readers.set()
            for thread in readers:
                thread.join(timeout=1)
            writer_thread.join(timeout=1)
            for stream in (process.stdin, process.stdout, process.stderr):
                try:
                    if stream:
                        stream.close()
                except OSError:
                    pass

        elapsed_ms = int((time.monotonic() - started) * 1000)
        stdout_text = bytes(buffers["stdout"]).decode("utf-8", errors="replace")
        stderr_text = bytes(buffers["stderr"]).decode("utf-8", errors="replace")
        if timed_out or output_limit_hit.is_set():
            self._remove_container(container_name)
            reason = "Превышено время выполнения." if timed_out else "Превышен лимит вывода."
            failed_tests = [
                {"id": case["id"], "name": case["name"], "status": "error",
                 "expected": case["expected_stdout"], "actual": "", "error": reason,
                 "duration_ms": elapsed_ms}
                for case in normalized_tests
            ]
            return {
                "status": "failed", "passed": 0, "total": len(failed_tests),
                "tests": failed_tests, "error": reason, "stdout": stdout_text,
                "stderr": stderr_text, "sandbox": "docker", "duration_ms": elapsed_ms,
            }

        marker = "__NEUROJARVIS_RESULT__"
        report = None
        for line in reversed(stderr_text.splitlines()):
            if marker in line:
                try:
                    report = json.loads(line.split(marker, 1)[1])
                except json.JSONDecodeError:
                    report = None
                break
        if report is None:
            security_marker = "__NEUROJARVIS_SECURITY_ERROR__"
            if security_marker in stderr_text:
                details = stderr_text.split(security_marker, 1)[1].splitlines()[0]
                details = details.strip() or "seccomp setup failed"
                reason = f"Контейнер не смог установить запрет запуска процессов: {details}. Код ученика не запускался."
                raise SandboxUnavailable(reason)
            if process.returncode == 137 or "out of memory" in stderr_text.lower():
                reason = "Контейнер превысил лимит памяти и был остановлен."
                failed_tests = [
                    {"id": case["id"], "name": case["name"], "status": "error",
                     "expected": case["expected_stdout"], "actual": "", "error": reason,
                     "duration_ms": elapsed_ms}
                    for case in normalized_tests
                ]
                return {
                    "status": "failed", "passed": 0, "total": len(failed_tests),
                    "tests": failed_tests, "error": reason, "stdout": stdout_text,
                    "stderr": stderr_text, "sandbox": "docker", "duration_ms": elapsed_ms,
                }
            details = stderr_text[-1500:] or stdout_text[-1500:] or f"docker exited with code {process.returncode}"
            reason = f"Изолированный исполнитель не вернул отчёт: {details}"
            raise SandboxUnavailable(reason)
        results = report.get("results", [])
        passed = sum(1 for item in results if item.get("status") == "passed")
        return {
            "status": "passed" if results and passed == len(results) else "failed",
            "passed": passed, "total": len(results), "tests": results,
            "stdout": stdout_text, "stderr": stderr_text,
            "error": "", "sandbox": "docker", "duration_ms": elapsed_ms,
        }

    def _remove_container(self, name: str) -> None:
        if not self.docker_path:
            return
        try:
            subprocess.run([self.docker_path, "rm", "--force", name], capture_output=True, timeout=3, check=False)
        except (OSError, subprocess.TimeoutExpired):
            pass
