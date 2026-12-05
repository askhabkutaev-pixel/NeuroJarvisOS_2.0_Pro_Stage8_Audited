# ADR 0001 — Shared modular monolith for three NeuroJarvis modes

- Status: Accepted for Stage 2 backend foundation
- Date: 2026-12-01

## Context

NeuroJarvis has a working legacy Windows desktop assistant and needs Programming and English learning modes. Rewriting the Assistant would risk losing its existing integrations. Creating one AI/database/voice process per mode would duplicate resources and create lifecycle conflicts.

## Decision

Keep a single Python process and one `AppContext`. The context owns one `ChatStore`/SQLite connection, one `AICore` provider, `EventBus`, `AppState`, `LifecycleManager`, `NotificationCenter`, one `ModeRouter`, and the existing validated ToolRegistry. Mode-specific services receive these dependencies by constructor injection.

Existing `agent.orchestrator.AgentOrchestrator` remains responsible for legacy validated Windows tool plans. `application.ModeRouter` routes a request to Assistant, Programming or English service; it is not a second Windows tool executor.

Learning data is added through versioned SQLite migrations in the same database file as Assistant chat history. Existing `chats` and `messages` tables are retained.

## Security decisions

Learner code is untrusted. The CodeEvaluator depends on a `CodeRunner` interface, with DockerSandboxRunner as the production adapter. The runner requires a preloaded image, no network/host mounts, read-only root, unprivileged user, dropped capabilities, no-new-privileges, resource limits and a seccomp process restriction. It fails closed if Docker or security bootstrap is unavailable; there is no host subprocess fallback.

English voice capability is provider-specific. Vosk must use a separate English model; Russian Silero is not reused as English TTS. Windows SAPI is used only if an English voice is installed.

## Consequences

- The existing Assistant UI and tool implementations are preserved.
- New services can be tested without PyQt, Ollama, Docker or audio devices through injected providers.
- Three-mode screens, editor and live English voice UI still require a later UI integration phase.
- Docker/container isolation reduces risk but is not a mathematical guarantee against kernel/runtime vulnerabilities.
