"""Portable hardware discovery and conservative adaptive performance policies.

GPU support is optional: this module only reports execution providers exposed by
an installed ONNX Runtime. Ollama manages its own GPU/CPU placement separately.
"""
from __future__ import annotations

import os
import platform
from dataclasses import asdict, dataclass
from enum import Enum
from typing import Callable


class PerformanceProfile(str, Enum):
    LOW = "low"
    BALANCED = "balanced"
    HIGH_PERFORMANCE = "high_performance"


@dataclass(frozen=True, slots=True)
class HardwareSnapshot:
    logical_cpu_count: int
    physical_cpu_count: int
    total_memory_gb: float
    available_memory_gb: float
    screen_width: int = 0
    screen_height: int = 0
    gpu_providers: tuple[str, ...] = ()
    os_name: str = "unknown"
    architecture: str = "unknown"

    @property
    def gpu_acceleration_available(self) -> bool:
        return any(provider != "CPUExecutionProvider" for provider in self.gpu_providers)

    def to_dict(self) -> dict:
        result = asdict(self)
        result["gpu_providers"] = list(self.gpu_providers)
        result["gpu_acceleration_available"] = self.gpu_acceleration_available
        return result


@dataclass(frozen=True, slots=True)
class PerformancePolicy:
    requested_profile: str
    profile: PerformanceProfile
    camera_fps: int
    camera_width: int
    camera_height: int
    orb_fps: int
    max_background_threads: int
    monitor_interval_seconds: float
    animations_enabled: bool
    ai_num_ctx_limit: int
    ai_keep_alive: str | None
    max_parallel_ai_requests: int
    explanation: str


def available_gpu_providers() -> tuple[str, ...]:
    """Return ONNX Runtime providers when installed; never require CUDA or ORT."""
    try:
        import onnxruntime  # type: ignore[import-not-found]
        providers = onnxruntime.get_available_providers()
        return tuple(sorted({str(item) for item in providers}))
    except Exception:
        return ()


def detect_hardware(
    screen_size: tuple[int, int] | None = None,
    *,
    gpu_provider_probe: Callable[[], tuple[str, ...]] = available_gpu_providers,
) -> HardwareSnapshot:
    """Collect a lightweight hardware snapshot with graceful optional-dependency fallback."""
    logical = max(1, int(os.cpu_count() or 1))
    # Respect per-process CPU affinity on Linux/Unix containers when available.
    # On Windows, psutil's affinity API is used as a fallback if supported.
    try:
        affinity = getattr(os, "sched_getaffinity", None)
        if callable(affinity):
            logical = max(1, min(logical, len(affinity(0))))
    except (OSError, PermissionError, TypeError):
        pass
    physical = logical
    total_gb = 0.0
    available_gb = 0.0
    try:
        import psutil  # type: ignore[import-not-found]
        physical = max(1, min(logical, int(psutil.cpu_count(logical=False) or logical)))
        try:
            affinity_cpus = psutil.Process().cpu_affinity()
            if affinity_cpus:
                logical = max(1, min(logical, len(affinity_cpus)))
        except (AttributeError, OSError, psutil.Error):
            pass
        vm = psutil.virtual_memory()
        total_gb = float(vm.total) / (1024 ** 3)
        available_gb = float(vm.available) / (1024 ** 3)
    except Exception:
        # psutil is part of the Windows requirements but profile detection remains
        # operational if it is missing or the OS memory API fails.
        try:
            if hasattr(os, "sysconf"):
                pages = int(os.sysconf("SC_PHYS_PAGES"))
                page_size = int(os.sysconf("SC_PAGE_SIZE"))
                total_gb = pages * page_size / (1024 ** 3)
                available_gb = total_gb
        except (OSError, ValueError, TypeError):
            pass

    width, height = (int(screen_size[0]), int(screen_size[1])) if screen_size else (0, 0)
    try:
        providers = tuple(gpu_provider_probe())
    except Exception:
        providers = ()
    return HardwareSnapshot(
        logical_cpu_count=logical,
        physical_cpu_count=physical,
        total_memory_gb=max(0.0, total_gb),
        available_memory_gb=max(0.0, available_gb),
        screen_width=max(0, width),
        screen_height=max(0, height),
        gpu_providers=providers,
        os_name=platform.system(),
        architecture=platform.machine(),
    )


def recommend_profile(hardware: HardwareSnapshot) -> PerformanceProfile:
    """Conservative thresholds based on broadly portable CPU/RAM capacity."""
    if (
        hardware.total_memory_gb < 8.0
        or hardware.logical_cpu_count <= 2
        or (0.0 < hardware.available_memory_gb < 1.25)
    ):
        return PerformanceProfile.LOW
    if (
        hardware.total_memory_gb >= 24.0
        and hardware.logical_cpu_count >= 8
        and (hardware.available_memory_gb <= 0.0 or hardware.available_memory_gb >= 4.0)
    ):
        return PerformanceProfile.HIGH_PERFORMANCE
    return PerformanceProfile.BALANCED


def resolve_performance_policy(
    requested_profile: str = "auto",
    hardware: HardwareSnapshot | None = None,
) -> tuple[HardwareSnapshot, PerformancePolicy]:
    snapshot = hardware or detect_hardware()
    requested = str(requested_profile or "auto").strip().lower()
    if requested == "auto":
        selected = recommend_profile(snapshot)
    else:
        try:
            selected = PerformanceProfile(requested)
        except ValueError:
            requested = "auto"
            selected = recommend_profile(snapshot)

    cpus = max(1, snapshot.logical_cpu_count)
    if selected is PerformanceProfile.LOW:
        policy = PerformancePolicy(
            requested, selected, 10, 480, 360, 10, 2, 4.0,
            False, 4096, "0", 1,
            "Экономный режим: снижены частота камеры и анимации, ограничен контекст AI и удержание модели в памяти.",
        )
    elif selected is PerformanceProfile.HIGH_PERFORMANCE:
        policy = PerformancePolicy(
            requested, selected, 24, 960, 540, 30, min(8, cpus), 1.5,
            True, 16384, None, 1,
            "Высокая производительность: повышены частота анимации/камеры и лимит фонового пула; AI не запускает параллельные потоки сверх контракта провайдера.",
        )
    else:
        policy = PerformancePolicy(
            requested, selected, 15, 640, 480, 15, min(4, max(2, cpus)), 2.5,
            True, 8192, None, 1,
            "Сбалансированный режим: умеренные настройки камеры, интерфейса и фонового пула.",
        )
    # Large displays increase repaint/compositing work. Keep the requested quality
    # profile, but trim background camera/animation cadence below HIGH on 4K screens.
    if snapshot.screen_width * snapshot.screen_height >= 3840 * 2160 and selected is not PerformanceProfile.HIGH_PERFORMANCE:
        from dataclasses import replace
        policy = replace(
            policy,
            camera_fps=max(5, policy.camera_fps - 2),
            orb_fps=max(5, policy.orb_fps - 2),
            explanation=policy.explanation + " Для 4K-дисплея частота фонового превью и анимации дополнительно уменьшена.",
        )
    return snapshot, policy


def effective_ai_settings(config, policy: PerformancePolicy) -> tuple[int, str]:
    """Return profile-bounded AI settings without modifying the user's saved config."""
    num_ctx = max(2048, min(int(config.num_ctx), policy.ai_num_ctx_limit))
    keep_alive = policy.ai_keep_alive or str(config.keep_alive)
    return num_ctx, keep_alive
