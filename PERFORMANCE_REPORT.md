# NeuroJarvis OS 2.0 Pro — Stage 7 Performance Report

**Report date:** 2026-12-01  
**Benchmark artifact:** `reports/stage7_performance_benchmark.json`  
**Result scope:** Linux build container only; this is not a measurement of the user's Windows PC.

## 1. Environment actually measured

| Field | Observed value |
|---|---|
| OS | Linux 6.18.64 x86_64 (glibc 2.41) |
| Python | CPython 3.13.5, GCC 14.2.0 |
| Logical/physical CPUs visible | 3 / 3 |
| RAM visible to `psutil` | 5.81 GiB total; about 4.57 GiB available at sample time |
| Screen dimensions | 0×0 (headless session) |
| GPU providers | None reported; `onnxruntime` is not installed |
| Auto-selected performance profile | LOW |
| Docker CLI | Not installed |
| PyQt5 | Not installed |
| Ollama endpoint | No response at `127.0.0.1:11434` |

This environment is neither Windows 11 / CPython 3.12 nor a physical Windows desktop. No model, device, webcam, microphone, or physical GPU was measured.

## 2. Reproducible command

Executed from the project root:

```bash
python scripts/benchmark_performance.py --iterations 5 --messages 2500 --reads 100 --output reports/stage7_performance_benchmark.json
```

The default benchmark does not open a camera or microphone and does not send an Ollama request. It uses a deterministic in-process provider for backend routing latency and a temporary SQLite database seeded with synthetic messages. The import-startup measurement launches a child Python interpreter.

## 3. Measurements from this run

| Measurement | Result |
|---|---:|
| Backend import/startup subprocess, 5 samples — median | 813.402 ms |
| Backend import/startup subprocess — p95 | 1,008.299 ms |
| Parent benchmark process CPU time | 0.830 s |
| Parent benchmark process average CPU (one-core scale) | 16.09% |
| Benchmark wall time | 5.158 s |
| Process RSS before benchmark | 100,032,512 B (95.40 MiB) |
| Process RSS after benchmark | 104,902,656 B (100.00 MiB) |
| Process RSS delta | +4,870,144 B (+4.64 MiB) |
| SQLite inserted messages | 2,500 |
| SQLite insertion duration | 117.491 ms |
| SQLite insertion throughput | 21,278.27 messages/s |
| SQLite history read, 100 samples — median | 5.375 ms |
| SQLite history read — p95 | 8.770 ms |
| SQLite database size before close | 684,032 B |
| Python lesson list — median / p95 | 0.088 / 0.201 ms |
| Python task list — median / p95 | 0.153 / 0.656 ms |
| English progress read — median / p95 | 0.057 / 0.229 ms |
| Assistant ModeRouter deterministic request — median / p95 | 0.458 / 0.620 ms |
| Lessons/tasks visible to backend benchmark | 8 / 8 |

The raw JSON is the source of truth for the measurements. This is one run with five samples for most latency measurements and 100 SQLite reads; it is not a statistically broad benchmark.

## 4. Optimizations present in this build

- **SQLite:** WAL-related connection settings, `synchronous=NORMAL`, bounded cache, in-memory temp store, mmap hint, WAL checkpoint tuning, query optimization on close, and idempotent close.
- **Camera:** configurable bounded preview resolution/FPS, buffer-size hint, frame pacing, reuse of converted RGB frames during MediaPipe processing, cleanup through worker shutdown.
- **UI:** visible-widget-aware orb animation, profile-controlled cadence and reduced-motion behavior.
- **Speech queue:** bounded pending utterances, replacement of stale queued speech under backpressure, interruption that signals active playback and clears pending utterances, cooperative close.
- **Adaptive performance:** automatic CPU/RAM recommendation plus manual LOW/BALANCED/HIGH PERFORMANCE selection; profile policy updates camera, orb, Qt background pool, monitoring cadence and AI request settings.
- **GPU portability:** no mandatory NVIDIA CUDA dependency. Optional ONNX Runtime providers are capability information; Ollama selects its own compatible accelerator or CPU backend.
- **Worker lifecycle:** Programming/English service and playback QThreads release references after completion; action-plan workers are tracked and cooperatively cancelled during application shutdown.

## 5. Tests not run or not possible here

| Area | Result | Reason |
|---|---|---|
| Real Docker learner-code execution | Not run | Docker CLI/engine absent; runner fails closed |
| Windows native sandbox (AppContainer / Restricted Token / Job Object / Windows Sandbox) | Not implemented / not run | No audited native runner or Windows test host in this project build |
| PyQt GUI launch, real click flow, DPI/layout and paint cadence | Not run | PyQt5 and interactive display unavailable |
| Live Ollama response, token throughput and GPU placement | Not run | Local Ollama endpoint unavailable; no model loaded |
| Camera capture / MediaPipe gesture processing | Not run | No camera; MediaPipe is not installed |
| English Vosk transcription | Not run | Vosk is not installed; no explicit model/audio test supplied |
| Windows SAPI English TTS | Not run | Windows and installed English SAPI voice unavailable |
| Windows CPU/GPU/VRAM counters | Not run | Linux container, no physical GPU/runtime exposed |
| Long endurance / leak test | Not run | No target Windows runtime or multi-hour device session |

Optional benchmark flags are documented in `scripts/benchmark_performance.py`: `--ollama`, `--camera-index`, `--audio-file` plus `--vosk-model`, and `--gui` from an active desktop session.

## 6. Interpretation and limits

These are one-run measurements from one constrained Linux container. They are not universal results and must not be extrapolated to all LOW/BALANCED/HIGH PCs. RSS delta is not peak memory. Startup includes interpreter startup plus imports, not a full PyQt cold launch. Parent CPU time excludes child-process CPU time used by startup measurements. Backend latency uses a deterministic test provider and does not measure model inference. Qt paint-event sampling is not GPU FPS. Camera capture-only reads are not a complete MediaPipe gesture benchmark.

Earlier Stage 5 runs used different database state and benchmark code versions; they are not combined with this result and no numeric speed-up is claimed.

## 7. Profile recommendations

- **LOW:** entry-level systems, 4–8 GiB RAM, low available memory, or very few logical CPUs. Keep camera/gesture processing opt-in and use a smaller local model/context if inference pressure occurs.
- **BALANCED:** typical modern laptops/desktops with around 8–23 GiB RAM and adequate CPU availability.
- **HIGH PERFORMANCE:** systems with at least 24 GiB RAM, at least 8 logical CPUs and sufficient free memory. Choose a model that fits actual VRAM/system RAM.

These are configuration heuristics, not hardware certification. The profile engine does not continuously re-profile under transient load. Camera driver FPS/resolution hints may be ignored. AI Core request concurrency remains one to preserve stream/cancellation semantics.
