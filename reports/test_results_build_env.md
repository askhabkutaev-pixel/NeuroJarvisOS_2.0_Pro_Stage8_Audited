# Test results — build environment

Date: 2026-12-01 15:00 UTC  
Environment: Linux 6.18.64 x86_64, CPython 3.13.5.

| Check | Result |
|---|---|
| `python -m pytest -q` | **102 passed, 0 failed** (0.79 s) |
| `python -m compileall -q neurojarvis main.py scripts tests` | Passed (exit 0) |
| `python scripts/backend_smoke.py` | Passed: `NeuroJarvis backend smoke check: OK` |
| Core backend import matrix | 9 modules passed |
| Full Qt/vision import matrix | Not complete: import of `neurojarvis.vision.camera_worker` requires PyQt5; PyQt5 is not installed in this environment |
| Benchmark | Completed; exact JSON in `performance_benchmark_build_env.json` |
| Stage 6 backend acceptance | 6 passed, 1 blocked/failed: Docker CLI missing; exit code 1 intentionally retained |

Stage 6 acceptance details: shared mode routing, Programming test-double submit/persistence, English A1 conversation/correction/persistence, lifecycle shutdown and persistence-after-reopen passed. Real Docker sandbox availability failed. No student code was executed by the test double.

Optional runtime discovery: `PyQt5=false`, `cv2=true`, `mediapipe=false`, `vosk=false`, `sounddevice=false`, `onnxruntime=false`, `psutil=true`. Ollama and camera/audio/GUI opt-in probes were not run.
