from __future__ import annotations

import logging
import os
import platform
from dataclasses import dataclass

import psutil

log = logging.getLogger(__name__)


@dataclass(slots=True)
class ResourceSnapshot:
    cpu_percent: float
    ram_percent: float
    ram_used_gb: float
    ram_total_gb: float
    gpu_percent: float | None
    gpu_name: str


class SystemMonitor:
    """Low-frequency CPU/RAM sampler; GPU usage is queried only when available."""

    def __init__(self) -> None:
        psutil.cpu_percent(interval=None)
        self._gpu_name = "GPU (Windows Performance Counters)"
        self._gpu_connection = None
        self._gpu_connection_attempted = False

    def _gpu_usage_windows(self) -> float | None:
        if os.name != "nt":
            return None
        try:
            if not self._gpu_connection_attempted:
                self._gpu_connection_attempted = True
                import wmi  # optional dependency
                self._gpu_connection = wmi.WMI(namespace="root\\cimv2")
            if self._gpu_connection is None:
                return None
            values = [float(item.UtilizationPercentage) for item in
                      self._gpu_connection.Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine()]
            values = [v for v in values if 0 <= v <= 100]
            # Per-engine values are not additive: use the busiest engine as a proxy, not total adapter load.
            return max(values) if values else None
        except Exception:
            log.debug("GPU performance counters unavailable", exc_info=True)
            return None

    def snapshot(self) -> ResourceSnapshot:
        cpu = float(psutil.cpu_percent(interval=None))
        vm = psutil.virtual_memory()
        gpu = self._gpu_usage_windows()
        return ResourceSnapshot(
            cpu_percent=max(0.0, min(cpu, 100.0)),
            ram_percent=float(vm.percent),
            ram_used_gb=vm.used / (1024 ** 3),
            ram_total_gb=vm.total / (1024 ** 3),
            gpu_percent=gpu,
            gpu_name=self._gpu_name if gpu is not None else "GPU: нет доступных счётчиков",
        )

    @staticmethod
    def diagnostic_summary() -> dict[str, str]:
        return {
            "os": f"{platform.system()} {platform.release()}",
            "python": platform.python_version(),
            "architecture": platform.machine(),
            "cpu": platform.processor() or "Не определён",
            "ram_gb": f"{psutil.virtual_memory().total / (1024 ** 3):.1f}",
        }
