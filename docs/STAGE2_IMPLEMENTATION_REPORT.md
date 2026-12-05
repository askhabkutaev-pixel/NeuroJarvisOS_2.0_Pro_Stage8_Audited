# NeuroJarvis OS — Stage 2 implementation report

**Status:** backend foundation implemented; target-machine integrations remain partially unverified.

## 1. Scope delivered

The project remains a local-first PyQt5 Windows desktop application. The original source was not discarded or rewritten from scratch: legacy package modules were moved beneath the importable `neurojarvis/` package, and the original desktop launcher remains at repository root.

A shared `AppContext` now owns the SQLite store, learning repository, AI Core/provider, mode router, EventBus, application state, lifecycle manager, notifications, and the one validated desktop `ToolRegistry`. Programming and English services use that shared context and do not create their own database or Ollama client.

### Shared backend

- Provider-neutral `AICore`, immutable validated `AISettings`, `OllamaProvider` adapter, bounded context construction, removal of caller-supplied system messages, secret-key filtering, and serialized provider streams.
- `ModeRouter` for `assistant`, `programming`, and `english`; runtime mode switching; saved per-mode chat history in the existing `chats/messages` tables; one-message follow-ups restore persisted conversation context.
- Thread-safe EventBus, AppState, LifecycleManager, NotificationCenter, profile/settings repository, shared desktop ToolRegistry.
- Legacy Windows tool execution remains behind existing ActionValidator/ToolRegistry checks and confirmation callbacks. Educational mode services are not granted implicit desktop actions.

### Programming Mode

- Python curriculum with ordered lessons and tasks across multiple difficulty levels.
- Server-side placement quiz; client receives options but not the answer key. Only selected option IDs are accepted and scored by the backend.
- LessonManager, TaskManager, MentorEngine, HintEngine and persisted hint history, CodeEvaluator, ProgressTracker, PythonLearningPath and MistakeAnalyzer.
- Public task list omits reference solutions. Mentor gives incremental guidance by default and reveals the reference solution only when explicitly requested.
- Test result records include expected/actual output, passed/total, per-test status and errors.
- Docker-only Python runner with fail-closed behavior, no host mounts, no network, read-only root filesystem, non-root UID, dropped capabilities, no-new-privileges, PID/CPU/memory/time/output limits, and an in-container seccomp process restriction. No local `subprocess` execution fallback exists.
- Infrastructure unavailability is not counted as a learner mistake or progress attempt; Mentor explicitly reports that the code was not run.

### English Mode

- Approximate CEFR placement (A1–C1), scenario catalog (introductions, travel, shopping, daily conversation, work, interview), persisted dialogue turns, and natural role-play prompts.
- Rule-based starter GrammarAnalyzer, corrections in the response contract, vocabulary storage, spaced-review scheduling, listening exercises, transcript-based pronunciation comparison, progress statistics and exercise-attempt history.
- File-based voice workflow: English Vosk STT → tutor session → optional English TTS. The Vosk model is loaded once per provider instance. Windows SAPI is used only if an English system voice exists. The Russian Silero voice is not misrepresented as English.

### Storage and operations

- SQLite schema migrations v1–v3; existing chats receive `mode='assistant'` by default, preserving the legacy conversation rows.
- Profile, settings, lessons, tasks, submissions, programming progress, mistakes, hints, English sessions/turns, vocabulary/reviews, CEFR assessments, exercises/attempts, notifications and metadata-only interaction events share one SQLite database.
- Backup uses SQLite Online Backup API.
- README and AGENTS.md updated with architecture, API contracts, startup, test, backup and Docker setup instructions.

## 2. Validation executed in this environment

| Check | Result | Notes |
|---|---|---|
| `pytest -q` | **68 passed** | Unit + integration tests; deterministic fake AI and runner providers |
| `python -m compileall -q neurojarvis main.py` | **Passed** | All Python files compile under the available interpreter |
| `python scripts/backend_smoke.py` | **Passed** | Builds one shared AppContext, checks programming/English catalogs, routes an Assistant request and closes resources |
| Legacy pure-Python import smoke | **Passed** | `config`, `OllamaClient`, `ChatStore`, `ToolRegistry` import successfully |
| SQLite online backup exercise | **Passed** | Created a consistent backup and reopened the backup DB |
| Actual Docker execution | **UNVERIFIED** | Docker CLI is not installed in the current runtime; fail-closed behavior is covered by tests |
| Desktop entrypoint / Qt GUI | **UNVERIFIED** | PyQt5 is not installed in the current runtime |
| Real Ollama model call | **UNVERIFIED** | No Ollama server/model attached to this runtime |
| Real Vosk/SAPI voice | **UNVERIFIED** | Vosk, comtypes, and sounddevice are not installed; Windows SAPI requires target Windows |
| Windows system actions, camera, MediaPipe | **UNVERIFIED** | Current runtime is Linux, not target Windows 11 |

Runtime used for checks: **Linux, CPython 3.13.5**. The intended target remains **Windows 11 x64 / CPython 3.12 x64**. Successful compilation/tests in this runtime are not a substitute for acceptance testing on that target.

## 3. Compatibility changes to original files

The following original files were modified in place after being moved into the package:

- `neurojarvis/config.py` — English Vosk model path setting and package-compatible configuration handling.
- `neurojarvis/entrypoint.py` — constructs the single AppContext, injects it into MainWindow, and handles lifecycle cleanup.
- `neurojarvis/interface/main_window.py` — accepts the shared context, syncs legacy model settings into AICore, uses the shared ToolRegistry confirmation callback, filters Assistant history by mode, and closes the shared lifecycle.
- `neurojarvis/interface/neuroos.py` — existing NeuroOS workflow accepts the shared ToolRegistry rather than constructing another registry in the main UI path.
- `neurojarvis/storage/database.py` — preserves the existing chat API while adding `mode`, transaction sharing and migrations.
- `README.md` — updated project guide and Stage 2 limitations.

The root `main.py` remains byte-identical to the original compatibility launcher. Original assistant modules for agents, Ollama workers, browser, vision, voice, computer control, system actions, UI widgets and other features remain in the package; existing code was not intentionally removed.

## 4. New files

### Shared application / AI / persistence

- `AGENTS.md`
- `pyproject.toml`
- `docs/decisions/0001-modular-monolith.md`
- `docs/STAGE2_IMPLEMENTATION_REPORT.md` (this report)
- `neurojarvis/ai/context.py`
- `neurojarvis/ai/core.py`
- `neurojarvis/ai/providers.py`
- `neurojarvis/app/__init__.py`
- `neurojarvis/app/context.py`
- `neurojarvis/app/events.py`
- `neurojarvis/app/lifecycle.py`
- `neurojarvis/app/notifications.py`
- `neurojarvis/app/state.py`
- `neurojarvis/application/mode_router.py`
- `neurojarvis/domain/models.py`
- `neurojarvis/modes/__init__.py`

### Mode services

- `neurojarvis/modes/assistant/__init__.py`
- `neurojarvis/modes/assistant/service.py`
- `neurojarvis/modes/english/__init__.py`
- `neurojarvis/modes/english/assessment.py`
- `neurojarvis/modes/english/conversation.py`
- `neurojarvis/modes/english/grammar.py`
- `neurojarvis/modes/english/learning.py`
- `neurojarvis/modes/english/scenarios.py`
- `neurojarvis/modes/english/service.py`
- `neurojarvis/modes/programming/__init__.py`
- `neurojarvis/modes/programming/curriculum.py`
- `neurojarvis/modes/programming/learning.py`
- `neurojarvis/modes/programming/runner.py`
- `neurojarvis/modes/programming/service.py`

### Data, voice and validation

- `neurojarvis/storage/learning_repository.py`
- `neurojarvis/storage/migrations.py`
- `neurojarvis/voice/providers.py`
- `scripts/backend_smoke.py`
- `scripts/backup_database.py`
- `scripts/prepare_python_sandbox.bat`
- `tests/conftest.py`
- `tests/integration/test_app_context.py`
- `tests/unit/test_app_core.py`
- `tests/unit/test_english.py`
- `tests/unit/test_programming.py`
- `tests/unit/test_storage.py`

## 5. Remaining integration and limitations

1. **Three-mode GUI is not part of this backend phase.** The current Assistant window is preserved; dedicated lesson/task/code-editor screens, English practice screens, mode navigation and progress visuals must be connected in the UI stage.
2. **Legacy Assistant chat still uses its existing `ChatWorker` / `OllamaClient` path** to preserve image and streaming behavior. The shared AICore is available via AppContext and used by new mode services; legacy Assistant settings are synchronized into AICore. Fully replacing the legacy worker requires a separate regression-tested migration, especially for image messages and cancellation.
3. **Docker runner has not been executed against Docker in this environment.** It is designed to fail closed, and its unavailable path is tested. Before enabling for real students, verify Docker Desktop Linux engine, image version, seccomp compatibility and limits on target Windows. This is defense-in-depth, not a guarantee against container-runtime/kernel vulnerabilities.
4. **Python tasks currently use stdin/stdout test contracts.** Function-signature tests, package installs, interactive notebooks and multi-file projects are not implemented.
5. **English CEFR and grammar are approximations.** The placement test and starter grammar rules are not a standardized exam or full syntactic parser. Listening exercises can be persisted and scored when an answer key is provided; without one, the result is manual-review rather than a fabricated score.
6. **Pronunciation is transcript similarity, not phoneme/acoustic scoring.** English voice input currently accepts a bounded WAV file. Live microphone streaming, audio-device lifecycle, latency handling and UI recording controls remain to be integrated.
7. **Windows SAPI English TTS needs an installed English voice.** The code reports unavailable when none is present; target Windows acceptance is still required.
8. **Actual Ollama model quality and model switching need target-device acceptance.** Unit tests validate provider routing and settings behavior with fake providers.
9. **Dependencies and packaging target Windows CPython 3.12.** The current runtime was Linux CPython 3.13 and did not have PyQt5/Vosk/comtypes/Docker installed, so those integrations cannot be reported as verified.

## 6. Completion statement

The Stage 2 backend implementation and its automated checks are complete within the limits above. No claim is made that the new three-mode UI, live English microphone path, real Docker execution, live Ollama inference, or Windows hardware integrations have been completed or verified. The project is ready for target-Windows integration/acceptance work, not for an unconditional production-security claim.
