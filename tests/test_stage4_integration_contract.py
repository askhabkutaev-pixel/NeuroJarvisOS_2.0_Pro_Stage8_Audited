from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_main_window_routes_voice_to_all_three_modes():
    source = (ROOT / "neurojarvis/interface/main_window.py").read_text(encoding="utf-8")
    assert 'if mode == "assistant"' in source
    assert 'if mode == "programming"' in source
    assert 'if mode == "english"' in source
    assert "submit_voice_text" in source
    assert "ModeRequest(" in source


def test_settings_expose_language_specific_models_and_volume():
    source = (ROOT / "neurojarvis/interface/dialogs/settings_dialog.py").read_text(encoding="utf-8")
    assert "english_voice_model_path" in source
    assert "voice_volume" in source
    assert "pause_browser_video_for_voice_questions" in source


def test_camera_mouse_control_is_separate_opt_in():
    source = (ROOT / "neurojarvis/vision/camera_worker.py").read_text(encoding="utf-8")
    assert "self._mouse_control_enabled = False" in source
    assert "set_mouse_control_enabled" in source
    assert "self._mouse_control_enabled and gesture" in source


def test_english_workspace_uses_tutor_and_audio_playback():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert "submit_voice_text" in source
    assert "ctx.english.send_message" in source
    assert "ctx.english.synthesize_audio" in source
    assert "winsound.PlaySound" in source
