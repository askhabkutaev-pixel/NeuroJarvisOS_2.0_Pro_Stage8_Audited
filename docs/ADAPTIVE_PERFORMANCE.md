# Adaptive performance profiles

## Scope

The profile engine is vendor-neutral. It samples logical/physical CPU availability, total and currently available RAM, OS/architecture, and screen size when the UI is available. CPU affinity is respected where the OS exposes it. It optionally lists the execution providers exposed by an installed ONNX Runtime; this is a capability indicator only, not proof that a workload is using a GPU.

The app does not require NVIDIA CUDA. Ollama selects the model runtime and accelerator it supports; when Ollama cannot use an accelerator, its own runtime may execute on CPU. NeuroJarvis does not force an incompatible GPU provider into Ollama.

## Automatic recommendation

- **LOW**: total RAM below 8 GiB, at most 2 logical CPUs, or currently available RAM below 1.25 GiB.
- **HIGH PERFORMANCE**: at least 24 GiB total RAM, at least 8 logical CPUs, and at least 4 GiB currently available RAM (or the OS does not report available RAM).
- **BALANCED**: all other configurations.

These thresholds are conservative heuristics and are intentionally not tied to CPU/GPU brand or model. They do not measure benchmark performance during startup. The user can override `auto` with any named profile in Settings.

## Policy table

| Resource | LOW | BALANCED | HIGH PERFORMANCE |
|---|---:|---:|---:|
| Camera capture request | 480×360, 10 FPS | 640×480, 15 FPS | 960×540, 24 FPS |
| AI orb timer | 10 FPS | 15 FPS | 30 FPS |
| Motion effects | reduced/disabled | enabled | enabled |
| Qt global thread pool | 2 | up to 4 | up to 8 |
| System monitor interval | 4.0 s | 2.5 s | 1.5 s |
| AI context ceiling | 4,096 | 8,192 | 16,384 |
| Ollama keep-alive override | `0` | user's saved setting | user's saved setting |
| Parallel AI requests | 1 | 1 | 1 |

A 4K display reduces camera and orb FPS by two in LOW/BALANCED. The camera driver may ignore requested FPS/resolution, so the worker also applies frame pacing; the effective device output still needs physical measurement. The actual screen dimensions are supplied by Qt when the UI is running; headless benchmarks report zero screen size.

## What the profiles affect

- Camera preview capture hints and worker pacing; MediaPipe hand recognition remains opt-in and mouse control continues to require a separate explicit opt-in.
- AI orb timer cadence and reduced-motion behavior; persistent animation runs only while visible.
- Qt global background thread-pool limit.
- System monitoring sample interval.
- Effective AI context and model retention for both the legacy Assistant Ollama worker and the shared Programming/English AI Core. User-saved settings are not changed.

The current AI provider and streaming interaction are single-request oriented, so concurrency stays at one even in HIGH PERFORMANCE. This avoids unverified overlapping stream/cancellation behavior. High profile does not invent parallel model throughput.

## GPU and CPU fallback

GPU providers are discovered only if optional `onnxruntime` is installed. `CPUExecutionProvider` alone is not considered GPU acceleration. AMD/Intel/NVIDIA hardware support is determined by the runtime/provider stack that is actually installed; the app does not install or require a vendor-specific runtime. Ollama's hardware placement is independent. A missing ONNX Runtime or provider probe failure is non-fatal and leaves the application operating with its regular CPU-capable paths.

## User override

Open **Settings → Adaptive performance** and select Auto, LOW, BALANCED, or HIGH PERFORMANCE. Selection is persisted in the user-local settings JSON. Invalid values are normalized to `auto`.

## Limits

The app uses resource-capacity heuristics rather than a continuous benchmark-driven governor. It does not automatically switch profile mid-session based on transient load. Camera settings are capture hints, not guarantees. Screen dimensions are read at startup; changing display/resolution while the app runs does not currently trigger a profile re-detection. AI hardware acceleration is controlled by Ollama, not this profile engine.


## Stage 7 acceptance note

Profiles are heuristic configuration presets, not dynamically load-tested guarantees. The current Linux container auto-selected LOW because it exposed three logical CPUs and about 5.81 GiB RAM. No Windows target hardware was available for LOW/BALANCED/HIGH performance comparison. Actual camera FPS and Ollama/GPU placement must be measured on each target runtime.
