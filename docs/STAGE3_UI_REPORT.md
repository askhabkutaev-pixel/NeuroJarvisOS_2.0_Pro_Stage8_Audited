# NeuroJarvis OS — Stage 3 UI implementation report

## Scope

The existing PyQt5 desktop application shell was extended. The Assistant Mode chat and its legacy handlers remain in place. Two additional workspaces were integrated into the same central page stack and share the existing `AppContext`.

## Implemented

### Shared shell
- Sidebar navigation for Assistant, Programming and English modes.
- Mode switching without application restart through the shared `ModeRouter`.
- Existing history, settings, system tools, model selector and Assistant input remain available.
- Reduced-motion toggle disables orb animation and button hover opacity animation.
- Orb now supports idle, listening, recognizing, thinking, speaking, synthesizing, executing, error and disabled visual states; animation runs only while visible and not in reduced-motion mode.

### Programming workspace
- Lesson and task navigation backed by `ProgrammingModeService`.
- Python source editor.
- Asynchronous solution submission through the existing Docker-only sandbox service.
- Test-by-test expected/actual/error output.
- Progressive hints and mentor feedback.
- Progress summary from the shared learning repository.

### English workspace
- Scenario and CEFR level selection.
- Start/end session actions.
- Asynchronous text conversation with tutor corrections.
- Level assessment using the existing assessment service.
- Vocabulary listing and adding words to the shared repository.
- WAV-file input through the configured English Vosk STT adapter.
- English TTS WAV playback using Windows `winsound` when an English SAPI voice is available.

## Files changed

- `neurojarvis/interface/main_window.py`
- `neurojarvis/interface/mode_workspaces.py` (new)
- `neurojarvis/interface/theme.py`
- `neurojarvis/interface/widgets/orb.py`
- `neurojarvis/interface/widgets/button_animations.py`
- `tests/test_mode_workspaces_static.py` (new)
- `README.md`
- `AGENTS.md`

## Verification

- `python -m compileall -q neurojarvis`: passed.
- `pytest -q`: 72 passed.
- `python scripts/backend_smoke.py`: passed.
- Actual GUI launch was not possible in the build environment because PyQt5 is not installed there. No claim is made that target-Windows visual or device integration has been runtime-verified.

## Known limitations

1. English Mode currently uses WAV-file input, not a live microphone capture UI. Assistant Mode retains the existing microphone path.
2. English voice playback requires Windows and an installed English SAPI voice. The English Vosk model path must be configured separately.
3. Docker must be installed and running for learner-code execution. The evaluator remains fail-closed if the sandbox is unavailable.
4. A Windows 11 / Python 3.12 run-through is still required for DPI, resizing, native audio playback, camera/voice coexistence, and visual QA.
5. The reduced-motion toggle disables continuous orb and hover opacity animation, but does not suppress every fade transition in the existing application.
