from __future__ import annotations

from typing import Any, Iterable


def resolve_input_device(
    configured_index: int,
    devices: Iterable[dict[str, Any]],
    default_index: int | None,
) -> tuple[int | None, str, bool]:
    """Resolve a configured microphone, falling back to the OS default safely.

    Returns ``(device_index, human_name, used_fallback)``. ``None`` means let
    PortAudio choose its own default input device.
    """
    device_list = list(devices)

    def is_input(index: int | None) -> bool:
        return (
            index is not None
            and 0 <= int(index) < len(device_list)
            and int(device_list[int(index)].get("max_input_channels", 0)) > 0
        )

    if configured_index >= 0 and is_input(configured_index):
        item = device_list[configured_index]
        return configured_index, str(item.get("name", f"Microphone {configured_index}")), False

    if is_input(default_index):
        item = device_list[int(default_index)]
        return int(default_index), str(item.get("name", "System default microphone")), configured_index >= 0

    return None, "System default microphone", configured_index >= 0
