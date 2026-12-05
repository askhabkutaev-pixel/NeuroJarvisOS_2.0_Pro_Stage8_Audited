from __future__ import annotations

from neurojarvis.config import AppConfig, ConfigStore
from neurojarvis.system.performance import (
    HardwareSnapshot,
    PerformanceProfile,
    effective_ai_settings,
    recommend_profile,
    resolve_performance_policy,
)


def hardware(cpu: int, ram: float, providers: tuple[str, ...] = ()) -> HardwareSnapshot:
    return HardwareSnapshot(
        logical_cpu_count=cpu,
        physical_cpu_count=max(1, cpu // 2),
        total_memory_gb=ram,
        available_memory_gb=ram / 2,
        screen_width=1920,
        screen_height=1080,
        gpu_providers=providers,
        os_name="test",
        architecture="x86_64",
    )


def test_automatic_profile_uses_generic_cpu_and_memory_thresholds():
    assert recommend_profile(hardware(2, 4)) is PerformanceProfile.LOW
    assert recommend_profile(hardware(6, 16)) is PerformanceProfile.BALANCED
    assert recommend_profile(hardware(16, 64)) is PerformanceProfile.HIGH_PERFORMANCE


def test_manual_profile_overrides_auto_recommendation():
    snapshot, policy = resolve_performance_policy("low", hardware(16, 64))
    assert snapshot.total_memory_gb == 64
    assert policy.profile is PerformanceProfile.LOW
    assert policy.camera_fps == 10
    assert policy.animations_enabled is False


def test_unknown_profile_falls_back_to_auto():
    _, policy = resolve_performance_policy("turbo", hardware(16, 64))
    assert policy.requested_profile == "auto"
    assert policy.profile is PerformanceProfile.HIGH_PERFORMANCE


def test_gpu_capability_is_optional_and_provider_agnostic():
    _, policy = resolve_performance_policy("balanced", hardware(8, 16, ("DmlExecutionProvider",)))
    assert policy.profile is PerformanceProfile.BALANCED


def test_ai_settings_are_bounded_by_selected_profile_without_mutating_config():
    config = AppConfig(num_ctx=16384, keep_alive="5m")
    _, low = resolve_performance_policy("low", hardware(4, 8))
    assert effective_ai_settings(config, low) == (4096, "0")
    assert config.num_ctx == 16384
    assert config.keep_alive == "5m"


def test_config_store_persists_profile_and_rejects_invalid_values(tmp_path):
    store = ConfigStore(tmp_path / "settings.json")
    config = AppConfig(performance_profile="high_performance")
    store.save(config)
    assert store.load().performance_profile == "high_performance"
    (tmp_path / "settings.json").write_text('{"performance_profile":"turbo"}', encoding="utf-8")
    assert store.load().performance_profile == "auto"


def test_4k_display_reduces_background_fps_for_low_and_balanced_profiles():
    snapshot = HardwareSnapshot(
        logical_cpu_count=8, physical_cpu_count=4, total_memory_gb=16,
        available_memory_gb=8, screen_width=3840, screen_height=2160,
    )
    _, balanced = resolve_performance_policy("balanced", snapshot)
    _, high = resolve_performance_policy("high_performance", snapshot)
    assert balanced.camera_fps == 13
    assert balanced.orb_fps == 13
    assert high.camera_fps == 24
    assert high.orb_fps == 30


def test_gpu_runtime_provider_is_reported_but_does_not_change_cpu_ram_tier():
    base = hardware(8, 16)
    accelerated = HardwareSnapshot(
        logical_cpu_count=base.logical_cpu_count,
        physical_cpu_count=base.physical_cpu_count,
        total_memory_gb=base.total_memory_gb,
        available_memory_gb=base.available_memory_gb,
        gpu_providers=("DmlExecutionProvider",),
    )
    assert recommend_profile(base) is recommend_profile(accelerated)
    assert accelerated.gpu_acceleration_available is True
