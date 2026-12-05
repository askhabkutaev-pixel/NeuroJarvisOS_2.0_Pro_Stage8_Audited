# NeuroJarvis OS — Stage 4 Integration Report

**Scope:** integrate Assistant, Programming and English modes with the shared runtime, live voice input/output, camera/gestures, validated Windows actions, browser-video assistance, application state and lifecycle.

**Build date:** 2026-12-01  
**Target:** Windows 11 x64 / CPython 3.12 x64  
**Verification environment:** Linux build container; PyQt5, sounddevice, Vosk and MediaPipe are not installed in this container.

## 1. Integration result

Stage 4 connects the current PyQt5 application shell to the shared application context. The existing Assistant chat and its action executor were retained for compatibility; the two learning workspaces use the shared backend services. One global microphone control chooses the recognition model and routing path from the currently active mode.

| Area | Implemented integration | Verification status |
|---|---|---|
| Shared runtime | One `AppContext`, `AICore`, `ModeRouter`, `EventBus`, `AppState`, `LifecycleManager`, and SQLite store | Automated integration tests passed |
| Assistant Mode | Live Russian Vosk transcript enters the existing chat pipeline; the existing allow-listed action executor and confirmation callback remain in use | Source integration and action-validator tests passed; real Windows app launch not run here |
| Programming Mode | Russian voice transcript is converted to a `ModeRequest(PROGRAMMING)` and routed through `ModeRouter`; response appears in the Mentor panel and optionally uses Silero | Mode routing, shared context and smoke tests passed; live mic/Ollama not available here |
| English Mode | English Vosk model routes live transcript into current scenario conversation; grammar corrections are displayed; optional English SAPI WAV response is played | English tutor/STT/TTS service tests and code-path checks passed; live Windows microphone/SAPI not run here |
| Microphone | Explicit device selection; fallback to OS default if selected device disappears; status message | Pure device-selection tests passed; hardware capture unverified |
| Russian speech output | Existing Silero path retained; output volume setting; stop event and echo suppression during playback | Compile and backend tests passed; actual audio output unverified |
| English speech output | Windows SAPI synthesis; WAV playback on worker thread; configurable volume; stop control | Provider/service tests passed where mocked; Windows SAPI playback unverified |
| Camera | Existing OpenCV capture and MediaPipe Hands worker retained; resources released in `finally` | Static integration only; physical camera unverified |
| Gesture control | Recognition is passive by default; mouse control is a separate explicit opt-in; cursor smoothing and scroll throttling retained | Static integration and compile tests passed; hand tracking accuracy unverified |
| Windows actions | Action allow-list, argument validation, no arbitrary shell tool, guarded process termination, confirmation callbacks for sensitive actions | New allow-list/security tests passed; actual app launch on Windows unverified |
| Video pause/resume | Optional pause/resume applies only to a running NeuroJarvis-managed Playwright session with a video element | Managed-session wrapper tests passed; real site/player not run here |
| Lifecycle | Cooperative worker stop, owned-worker close checks, browser session shutdown registered with lifecycle; shutdown timeout is surfaced as failure | Lifecycle regression test passed; real Qt close flow unverified |

## 2. Three end-to-end user flows

The following are the integrated code paths exercised through service/mocked-provider tests. They are **not claims of a live Windows hardware demonstration**.

### Flow A — Assistant: voice command opens an application

1. User activates the global microphone in Assistant Mode.
2. `SpeechRecognitionWorker` uses the configured Russian Vosk model and selected input device (or the OS default fallback).
3. Recognized phrase, for example `Открой Блокнот`, is inserted into the existing Assistant chat. With **Auto Dialogue** enabled it is submitted automatically; otherwise the user reviews and sends it.
4. The legacy Assistant worker receives the request. The model may return a structured action plan.
5. The plan is validated by `ActionValidator`; `open_app` is dispatched through the existing application launcher with `shell=False` and only known application aliases/registered paths. Unknown shell commands are not tools.
6. Result is reflected in the existing Assistant chat/action feedback. Sensitive operations continue to use confirmation callbacks.

**Not run here:** a real Windows Notepad launch via a physical microphone and a live Ollama model. This needs the target Windows machine and configured Ollama.

### Flow B — Programming: voice question gets a Python mentor response

1. User activates the global microphone in Programming Mode.
2. Russian Vosk returns a transcript.
3. MainWindow constructs a `ModeRequest` for `AppMode.PROGRAMMING`, including the voice source and learning progress.
4. `ModeRouter` invokes the Programming service using the shared `AICore` and configured Ollama provider.
5. The response is displayed in the Programming Mentor panel; optional Russian Silero TTS reads the answer.
6. The mode chat is stored in the shared SQLite `chats/messages` history.

**Verified:** programming mode routing with a deterministic test provider, shared context/history, compile checks and backend smoke check.  
**Not run here:** physical microphone, live Ollama and Windows audio playback.

### Flow C — English: voice conversation and corrections

1. User activates the global microphone in English Mode.
2. MainWindow selects `english_voice_model_path`, a separate English Vosk model; Russian Vosk is not used for English conversation.
3. The transcript enters the selected scenario session through `EnglishWorkspace.submit_voice_text()` and `EnglishModeService.send_message()`.
4. The tutor responds naturally; grammar corrections and short explanations are shown beside the dialogue.
5. If English voice output is enabled and an English SAPI voice is installed, the tutor response is synthesized to WAV and played by `AudioPlaybackWorker`.
6. The microphone transcript dispatch is blocked while the application is speaking and for a short echo-guard interval afterwards.

**Verified:** English service conversation, corrections, configured voice-provider contracts and the integration wiring.  
**Not run here:** physical mic, installed Windows English voice and audible response.

## 3. Voice subsystem details

- One global capture control is shared by the three modes.
- The current `AppState.mode` determines which Vosk model and route are used.
- The configured input device is checked against the current PortAudio device list. If the stored index is missing/invalid, the worker falls back to the OS default input device and emits a status message.
- Assistant and Programming use `voice_model_path` (Russian model). English uses `english_voice_model_path` (English model).
- Silero v4 remains the Russian TTS provider. English TTS is performed only by Windows SAPI when an English voice is available; Silero is not mislabeled as English.
- `voice_volume` is clamped to 0..1. Silero output is scaled before playback; English WAV PCM is scaled before playback when the WAV format is supported.
- Stop actions set cooperative stop events. No `QThread.terminate()` is used.
- Voice transcripts are displayed as text/subtitles in the active workspace. No raw microphone recording is persisted by default; the resulting submitted conversation is saved through the normal mode history.
- Settings changes update the shared `AppConfig`, AI settings and English file-based Vosk recognizer without rebuilding the whole application.

## 4. Camera and gesture safety

- Camera access is user-initiated from Tools. A camera status indicator in the main toolbar reflects active/inactive state.
- Hand recognition is passive. Recognition can show a gesture without controlling the desktop.
- Mouse control is off by default and requires the separate `Разрешить управление мышью жестами` option as well as gesture recognition.
- Cursor movement uses the existing smoothing; click has a debounce interval and scrolling is throttled.
- The camera worker releases `MediaPipe Hands` and `cv2.VideoCapture` in `finally`.
- Gesture events are only published as `gesture.detected` when the worker reports an actual recognized gesture, not merely when the feature is enabled.

Actual tracking stability, camera contention with other applications, lighting tolerance and movement quality require physical-device testing.

## 5. Computer-control safety

The existing `ActionValidator` and `_execute_one_step` route remain the sole action validation/execution path. Stage 4 adds regression tests confirming:

- `shell`/arbitrary shell commands are rejected;
- protected Windows processes (for example `lsass.exe`) cannot be terminated by name;
- non-HTTP/HTTPS URL schemes are rejected;
- valid HTTP/HTTPS destinations pass validation.

Application launches use known aliases/registered paths and `subprocess.Popen([...], shell=False)`. Force-closing applications/processes and shutdown/restart continue to require explicit confirmation. No educational-mode handler receives implicit desktop-control tools.

## 6. Managed video assistance

The new optional setting `pause_browser_video_for_voice_questions` defaults to `false`. When enabled, voice handling attempts to pause only the video element inside an already-running NeuroJarvis Playwright session. A resume button appears only if pause returned success. The integration does not control arbitrary desktop video players, other browser profiles, unsupported sites or a browser session that NeuroJarvis did not create/manage.

## 7. Event and lifecycle model

`AppState` stores a selected mode plus independent active flags: `IDLE`, `LISTENING`, `PROCESSING`, `SPEAKING`, `CAMERA_ACTIVE`, `GESTURE_ACTIVE`, `LEARNING`, `ERROR`. Mode switching does not reset unrelated camera/voice flags. MainWindow publishes mode, voice, camera, gesture and optional managed-video events through the shared `EventBus`.

Owned QThread workers are asked to stop cooperatively and the close flow waits for their `finished` signals. ToolsDialog owns its camera/monitor workers and waits for their completion before final close. `LifecycleManager` closes the shared AI provider, managed browser and SQLite store in reverse registration order. A Playwright close timeout now raises a lifecycle failure instead of being silently treated as success.

## 8. Files added or changed in Stage 4

Main integration changes:

- `neurojarvis/config.py`
- `neurojarvis/app/context.py`
- `neurojarvis/app/state.py`
- `neurojarvis/interface/main_window.py`
- `neurojarvis/interface/mode_workspaces.py`
- `neurojarvis/interface/dialogs/settings_dialog.py`
- `neurojarvis/interface/dialogs/tools_dialog.py`
- `neurojarvis/voice/workers.py`
- `neurojarvis/vision/camera_worker.py`
- `neurojarvis/system/actions.py`
- `neurojarvis/voice/devices.py` (new)
- `tests/unit/test_voice_devices.py` (new)
- `tests/unit/test_video_learning_controls.py` (new)
- `tests/unit/test_computer_action_security.py` (new)
- `tests/test_stage4_integration_contract.py` (new)
- `tests/unit/test_app_core.py`
- `README.md`
- `AGENTS.md`
- `docs/STAGE4_INTEGRATION_REPORT.md` (new)

## 9. Automated checks

Executed in the build environment:

```text
python -m compileall -q neurojarvis main.py   PASS
python -m pytest -q                           90 passed
python scripts/backend_smoke.py               PASS
```

The suite covers shared application context and all three mode routes, SQLite/history, Programming/English services, input-device fallback, managed-video wrappers, action allow-list/security, app-state flags and static PyQt UI wiring.

## 10. Environment limitations and acceptance checklist

The build container did not have these optional/target runtime packages:

- `PyQt5` — GUI cannot be launched or visually inspected in this environment.
- `sounddevice` — no physical mic playback/capture test.
- `vosk` — no real streaming recognition test.
- `mediapipe` — no hand tracking test (OpenCV was present, but no physical camera runtime verification was attempted).

Also unavailable here: Windows 11, Windows SAPI voices, local Ollama endpoint/model, Docker Desktop Linux engine and the managed Chromium browser session. Therefore no claims are made that hardware-dependent features were physically tested.

Before release on the target PC:

1. Install base/Windows dependencies and run `python main.py`.
2. Check the Ollama connection and issue one Assistant request.
3. Configure Russian and English Vosk model paths and test a microphone, including unplug/replug fallback.
4. Enable voice output, test volume and stop during playback; verify that speaker audio is not transcribed back.
5. Run the three mode voice flows above with a real local model.
6. Start/stop camera, verify passive gesture recognition, then separately opt in to mouse control and verify safe movement/click/scroll.
7. Enable the managed-video option and test a video opened through NeuroJarvis Playwright; verify unsupported external players are not touched.
8. Close the app during active mic, TTS, camera and AI work; confirm all resources release without forced thread termination.
9. Run the Python task only with Docker image/security checks available; verify fail-closed behavior with Docker unavailable.

**Conclusion:** Stage 4 backend and integration wiring are implemented and automated checks pass. The deliverable is ready for target-Windows hardware acceptance, not yet certified as hardware-verified release software.
