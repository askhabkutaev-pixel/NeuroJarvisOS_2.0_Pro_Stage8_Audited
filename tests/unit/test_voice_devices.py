from neurojarvis.voice.devices import resolve_input_device


def test_uses_explicit_microphone_when_available():
    devices = [
        {"name": "Speakers", "max_input_channels": 0},
        {"name": "USB microphone", "max_input_channels": 1},
    ]
    assert resolve_input_device(1, devices, 0) == (1, "USB microphone", False)


def test_falls_back_to_system_default_when_saved_device_disappears():
    devices = [
        {"name": "Speakers", "max_input_channels": 0},
        {"name": "Default Mic", "max_input_channels": 2},
    ]
    assert resolve_input_device(8, devices, 1) == (1, "Default Mic", True)


def test_default_selection_uses_os_default_without_fallback_warning():
    devices = [{"name": "Built-in microphone", "max_input_channels": 1}]
    assert resolve_input_device(-1, devices, 0) == (0, "Built-in microphone", False)


def test_when_no_default_is_known_portaudio_selects_its_default():
    assert resolve_input_device(-1, [], None) == (None, "System default microphone", False)
