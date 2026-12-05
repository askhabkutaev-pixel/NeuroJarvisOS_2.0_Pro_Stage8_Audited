"""Static UI contract checks; runtime Qt smoke tests run on Windows with PyQt5."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _tree(relative):
    return ast.parse((ROOT / relative).read_text(encoding="utf-8"))


def test_learning_workspaces_have_real_service_actions():
    tree = _tree("neurojarvis/interface/mode_workspaces.py")
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    for method in ("check_solution", "request_hint", "ask_mentor", "start_session", "send_reply", "assess_level", "add_word"):
        assert f"def {method}(" in source
    for service_call in (
        "programming.submit", "programming.hint", "programming.mentor_message",
        "english.start_conversation", "english.send_message", "english.assess_level",
        "english.add_vocabulary_word",
    ):
        assert service_call in source
    assert any(isinstance(node, ast.ClassDef) and node.name == "ProgrammingWorkspace" for node in tree.body)
    assert any(isinstance(node, ast.ClassDef) and node.name == "EnglishWorkspace" for node in tree.body)


def test_workspace_calls_are_dispatched_off_gui_thread():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert "class ServiceWorker(QThread)" in source
    assert "worker.start()" in source
    assert "self.ctx.programming.submit(task_id, code)" in source
    assert "self.ctx.english.send_message" in source
    assert "self.ctx.english.send_voice_message" in source
    assert "winsound.PlaySound" in source
    assert "class AudioPlaybackWorker(QThread)" in source


def test_main_window_exposes_three_modes_and_reduced_motion():
    source = (ROOT / "neurojarvis/interface/main_window.py").read_text(encoding="utf-8")
    for item in ("Assistant Mode", "Programming Mode", "English Mode", "activate_workspace_mode", "_set_reduced_motion"):
        assert item in source
    assert "self.input_frame.setVisible(mode == \"assistant\")" in source


def test_orb_animation_is_visibility_and_reduced_motion_aware():
    source = (ROOT / "neurojarvis/interface/widgets/orb.py").read_text(encoding="utf-8")
    assert "def set_reduced_motion" in source
    assert "def showEvent" in source
    assert "def hideEvent" in source
    assert '"recognizing"' in source and '"synthesizing"' in source and '"disabled"' in source


def test_adaptive_profile_is_applied_to_assistant_ai_and_tools_dialog():
    source = (ROOT / "neurojarvis/interface/main_window.py").read_text(encoding="utf-8")
    assert "effective_ai_settings(self.config, policy)" in source
    assert "camera_fps=policy.camera_fps" in source
    assert "camera_width=policy.camera_width" in source
    assert "monitor_interval=policy.monitor_interval_seconds" in source


def test_programming_workspace_renders_lesson_theory_and_sequence_status():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert "get_learning_path()" in source
    assert "lesson_content.setPlainText" in source
    assert 'status == "locked"' in source


def test_english_workspace_filters_scenarios_and_exposes_audio_practice():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert "list_scenarios(self._level)" in source
    assert "create_listening_exercise" in source
    assert "assess_pronunciation" in source
    assert "_release_service_worker" in source

def test_voice_file_worker_uses_valid_qthread_parent_and_success_signal():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert '), self._show_voice_turn,' not in source
    assert "worker.succeeded.connect(self._show_voice_turn)" in source


def test_programming_workspace_has_history_and_achievements():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    assert '"История решений"' in source
    assert "submission_history" in source
    assert "stat_achievements" in source


def test_listening_playback_uses_microphone_echo_guard_signals():
    source = (ROOT / "neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    start = source.index("    def play_listening_audio(")
    end = source.index("    def check_listening_answer(", start)
    method = source[start:end]
    assert "voice_speech_started.emit()" in method
    assert "voice_speech_finished.emit" in method


def test_english_workspace_exposes_cefr_course_and_real_submission_flow():
    import ast
    from pathlib import Path

    source = Path("neurojarvis/interface/mode_workspaces.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    workspace = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == "EnglishWorkspace")
    method_names = {node.name for node in workspace.body if isinstance(node, ast.FunctionDef)}
    assert {"_refresh_course_lessons", "_load_selected_course_lesson", "submit_course_answer", "_show_course_result"}.issubset(method_names)
    assert "list_course_lessons" in source
    assert "submit_course_answer" in source
    assert "accepted_answers" not in source
