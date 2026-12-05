# NeuroJarvis OS 2.0 Pro — Stage 8 audit against hackathon brief

## Source brief
The supplied 13-page PDF describes a self-study learning service. It allows a team to choose a target audience and learning problem; it explicitly gives programming and conversational English as examples. It welcomes visual explanations/animations. The jury evaluates thematic fit (5), originality (2), technical implementation (5), UI/UX (3), presentation (3), and AI architecture (2), for 20 points total. Presentation is mandatory and can earn up to 3 points. See the supplied brief, pages 2–5 and 9–13.

## Product positioning recommendation
Present NeuroJarvis primarily as a self-study platform for beginner/intermediate independent learners who want to acquire practical digital skills. The two learning tracks are:
- Python programming: lesson path, tasks, code submission, test feedback, hints, mentor feedback and persisted progress.
- Conversational English: CEFR-oriented scenarios, tutor feedback, vocabulary, listening and persisted progress.

Assistant Mode should be positioned as a supporting AI workspace, not as the main hackathon problem. This keeps the pitch focused on the brief's self-learning goal.

## Requirement-to-evidence map

| Brief criterion | What the project currently contains | Evidence / gap |
|---|---|---|
| Self-study service | Programming and English learning services/workspaces | Backend tests and source present; live learner journey still needs Windows GUI acceptance |
| Programming example | Python lessons/tasks, test-case evaluation, hints, progress | Docker-only runner. If Docker unavailable, code execution is unavailable. Do not silently run code on host |
| Conversational English | CEFR scenarios, conversation tutor, grammar feedback, vocabulary/listening/pronunciation workflows | Pronunciation score is transcript similarity, not phoneme/acoustic scoring; real English STT/TTS depends on configured providers |
| Choose target audience | Product can define one audience in pitch/onboarding | Current project docs should explicitly settle target audience; do not pitch as “for everyone” |
| Visual presentation | PyQt UI, orb, animations, mode workspaces | Static code and tests cannot certify actual Windows visual quality, DPI or every button |
| AI architecture | Shared AICore/provider abstraction, mode router, shared context | Explain local Ollama and offline fallback honestly; live Ollama not tested in this environment |
| Technical implementation | Modular services, SQLite persistence, tests, worker lifecycle | Windows, Qt, Docker, camera/mic and live model runtime remain hardware acceptance gates |
| Presentation | No evidence of a finished defense deck/script in this ZIP | Prepare a focused live demo and presentation; presentation is separately scored |

## Honest scoring posture
No score can be guaranteed. Based on repository evidence alone, thematic fit is strong because the product directly supports self-learning and includes two examples named in the brief. Technical implementation has a substantial modular backend and automated tests. UI/UX, real execution, live AI/audio/video and presentation points cannot be awarded confidently without a live demonstration and judging.

## Important scope decision: Python execution
The current runner is Docker-only and deliberately fails closed. Keep this security behavior. Do NOT replace it with plain `subprocess`, `exec` on the host, or a weak pseudo-sandbox. When Docker is unavailable, the UI must clearly explain that isolated code checking is unavailable and keep lesson reading, hints, examples and progress usable. If a hackathon demo machine cannot run Docker, demonstrate the educational flow with pre-recorded/test fixture feedback and label it as a demo fixture—not real student-code execution. Prefer installing and validating Docker on the actual demo machine.

## Acceptance checklist on target Windows 11
- [ ] Fresh install from README/setup scripts on clean Windows 11 + CPython 3.12.
- [ ] Start app; verify all navigation buttons, settings, dialogs, shortcuts, keyboard focus, scaling and animations.
- [ ] Switch Assistant → Programming → English → Assistant without restarting; verify no state leakage.
- [ ] Create learner profile; complete lessons; restart app; confirm progress and history persist.
- [ ] Programming: verify locked lesson enforcement; submit valid/invalid code in Docker; check timeout, memory, output and network restrictions; verify no host execution when Docker unavailable.
- [ ] English: complete an A1 scenario, save vocabulary, review due words, run listening and WAV pronunciation workflow; confirm English Vosk model and English SAPI voice separately if claiming speech support.
- [ ] Assistant: live Ollama response, streaming, cancellation, conversation persistence, voice input/output and action confirmation.
- [ ] Camera/gestures: explicit opt-in, camera release on stop/exit, no unintended mouse control.
- [ ] Shutdown: no stuck QThreads, child processes or database locks.
- [ ] Run `python -m compileall -q neurojarvis main.py`, `python -m pytest -q`, `python scripts/backend_smoke.py`, and `python scripts/stage6_acceptance.py`; preserve full logs.
- [ ] Record unavailable integrations instead of marking them passed.

## Demo narrative (recommended)
1. Explain the target learner and learning outcome in one sentence.
2. Open Programming: show a short lesson, task, learner submission and per-test feedback (only if Docker actually runs).
3. Open English: role-play a practical conversation, show a correction and vocabulary saved for later review.
4. Show persisted progress after returning to dashboard/reopening the app.
5. Explain the local AI architecture and what still works offline.
6. Close with limitations honestly stated.

## Stage 8 audit environment results
- ZIP integrity: passed (`ZipFile.testzip()` returned `None`).
- Archive contents: 129 entries; uncompressed payload 948,640 bytes.
- `pytest -q`: 117 passed in 1.06s.
- `compileall`: exit code 0.
- `scripts/backend_smoke.py`: passed.
- `scripts/stage6_acceptance.py`: exit code 1 because Docker CLI is absent. Its report confirms the programming flow using a deterministic runner test double only; it explicitly says no student code was executed.
- Current environment lacks PyQt5, Docker, Ollama endpoint, MediaPipe, Vosk, sounddevice and physical Windows audio/video hardware. `cv2` and `psutil` are present.
- The Python process emitted a spreadsheet-runtime warmup traceback from the host execution environment during startup. This was outside the NeuroJarvis project; the listed project commands still returned their stated exit codes.

## Release decision
**NOT READY FOR VERIFIED LIVE HACKATHON DEMO YET.** Backend regression tests pass, but the Docker runner acceptance gate fails in this environment and the target Windows GUI/live model/audio/video checks have not been performed. This is a verification boundary, not proof that those components are defective.
