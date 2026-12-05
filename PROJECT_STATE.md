# NeuroJarvis OS 2.0 Pro — Project State

**Updated:** 2026-12-01  
**Source inspected:** user-provided `NeuroJarvisOS_2.0_Pro_Final(3).zip`  
**Current work:** Stage 7 Production Hardening & Hackathon Excellence  
**Stage 7 code/tests:** hardening changes applied; available-environment suite passed  
**Hackathon demo readiness:** NOT READY FOR HACKATHON DEMO

## Product architecture

- One PyQt5 desktop application and one shared `AppContext`, profile, SQLite store, event infrastructure and lifecycle manager.
- `ModeRouter` routes Assistant, Programming and English requests. Programming and English use the shared provider-neutral `AICore`; Assistant UI retains its compatible legacy Ollama chat/action worker and existing media/history path.
- Programming mode includes an eight-lesson Python curriculum, eight initial tasks, task hints, mentor feedback, progress/history, sequential lesson gating and a Docker-isolated runner. There is no host-process fallback for learner code.
- English mode includes CEFR-oriented scenarios, AI tutor conversation, approximate grammar correction/placement, vocabulary, listening and pronunciation services, plus five authored course units (A1–C1) with theory, practice, ordered progression and persisted attempts.
- Existing voice, vision, camera, hand gesture, Windows automation and managed Playwright subsystems are retained.

## Stage 7 changes in this source

- Fixed English WAV workspace worker setup: result signal is connected correctly and the QWidget parent is passed as the QThread parent.
- CEFR selector now filters conversation scenarios and the five-unit course.
- Added a learner-facing English course tab with rules, vocabulary, question prompt, answer check, persisted attempts and progression A1→A2→B1→B2→C1. Correct-answer keys are not exposed in the service response. Backend rejects submissions for locked lessons.
- Added listening and WAV pronunciation practice controls to English workspace; audio playback signals guard against microphone echo. UI labels the pronunciation metric as transcript similarity, not phonetic quality.
- English AI-offline fallback is explicitly identified to the learner rather than represented as a live model response.
- Python workspace now renders lesson theory/objectives/examples, sequential path state, submission history and derived milestone achievements.
- Programming service enforces locked lesson state server-side; direct API calls cannot skip the path.
- QThread references are released on completion. AI Windows action-plan threads are tracked, cancellation-aware and included in application shutdown polling.
- Windows action-plan parsing fails closed when the strict `ActionValidator` is unavailable; the former weaker name-only fallback is not used.
- Stage 5 adaptive LOW/BALANCED/HIGH PERFORMANCE policy and earlier SQLite/camera/orb/speech-queue optimizations are retained.

## Current verification (2026-12-01)

| Check | Result |
|---|---|
| `python -m compileall -q neurojarvis main.py scripts tests` | Passed |
| `python -m pytest -q` | **117 passed, 0 failed** |
| `python scripts/backend_smoke.py` | Passed |
| `python scripts/stage6_acceptance.py` | Exit 1: non-Docker backend checks passed, Docker sandbox unavailable |
| `scripts/benchmark_performance.py` | Completed; see `reports/stage7_performance_benchmark.json` |
| Import sweep | 51 modules imported; 16 PyQt-dependent modules blocked only by missing `PyQt5` |
| Fresh production ZIP | 129 entries; CRC and extraction passed; extracted compileall, 117 tests, backend smoke and 9 core imports passed |

Acceptance details:
- Shared route checks: all three modes; same AICore and ChatStore; one persisted chat per mode.
- Programming acceptance: deterministic test double only; verifies task, submission and progress plumbing. It does **not** execute student code.
- English acceptance: A1 scenario conversation, correction and persisted turn verified. Separate unit tests exercise the ordered English course and persistence.
- Lifecycle and SQLite progress persistence: passed.
- Real Docker availability: failed because Docker CLI/engine is not installed in the current environment.

## Security boundaries

- Learner code is only sent to `DockerSandboxRunner`; when Docker is unavailable, the service returns `unavailable` and does not execute code in the NeuroJarvis process.
- Docker runner is defense-in-depth: no host mounts, no network, read-only root filesystem, dropped capabilities, no-new-privileges, non-root UID, PID/memory/CPU/output/time limits, and an in-container seccomp process-creation filter. Container/kernel/runtime escape risks are not mathematically eliminated.
- No native Windows AppContainer, Restricted Token, Job Object or Windows Sandbox runner is implemented in this release. Do not describe the current runner as a Docker-free Windows sandbox.
- Windows tool actions continue through strict action schema/allow-list validation and risk/confirmation behavior; model-generated arbitrary shell commands are not supported.

## Known limitations / unverified areas

- Target Windows 11 / CPython 3.12 / PyQt5 GUI and DPI layout have not been run in this Linux/Python 3.13 environment.
- The current environment lacks PyQt5, Docker, Ollama, MediaPipe, Vosk, sounddevice, comtypes and ONNX Runtime. Actual GUI, isolated learner-code execution, model inference, GPU placement, camera/gesture capture, microphone STT and Windows SAPI TTS are unverified.
- English currently has five focused CEFR micro-lessons, not a broad textbook-length CEFR curriculum. Placement and grammar checks are approximate/rule-based.
- Pronunciation feedback uses transcript similarity with `difflib`; it is not phoneme/acoustic pronunciation scoring.
- Assistant still uses its legacy chat/agent worker for compatibility; Programming and English use shared AICore.
- Docker image default is the mutable `python:3.12-alpine` tag; production deployment should provision and verify a trusted pinned image digest.
- The source ZIP did not include the original hackathon case PDF, so the exact judging rubric could not be re-audited from this attachment.
- Multi-hour endurance, leak, and device-specific load testing remain to be executed on real supported Windows hardware.

## Release decision

**NOT READY FOR HACKATHON DEMO** until a Windows 11 / CPython 3.12 machine validates GUI, local Ollama, Docker isolated code execution, and required audio/video devices; the exact hackathon PDF and demonstration requirements should also be checked. The package is a source candidate for that acceptance pass, not a certified production build.
