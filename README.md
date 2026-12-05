# NeuroJarvis OS 2.0 Pro — integrated AI assistant and learning platform

NeuroJarvis OS остаётся локальным desktop-приложением на PyQt5 для Windows 11 / CPython 3.12. В этой версии сохранён существующий Assistant Mode и добавлена общая backend-основа трёх режимов: Assistant, Programming и English.

## Что добавлено

- Единый `AppContext`: один SQLite `ChatStore`, профиль ученика, EventBus, состояние приложения, уведомления, AI Core, ModeRouter и общий ToolRegistry.
- `AICore` с провайдерным контрактом. Текущий `OllamaClient` используется через `OllamaProvider`; модель и параметры можно менять через `AISettings`.
- Programming Mode: учебные темы и задачи, постепенные подсказки с серверным сохранением порядка, Mentor Mode, реальные тестовые примеры, сохранение решений и прогресса, классификация ошибок и рекомендации повторения.
- Изолированный Python runner на Docker. При отсутствии Docker или нужного образа код не запускается. Обычный локальный `subprocess` fallback отсутствует.
- English Mode: приблизительная CEFR-оценка, сценарии общения, текстовые диалоги, ограниченный rule-based grammar analyzer, словарь и интервальное повторение, упражнения на аудирование и интерфейсы STT/TTS. Текст аудирования скрыт до первой попытки ответа и может быть открыт после неё.
- Английская речь: Vosk использует явно заданный путь к отдельной English-модели; Windows SAPI используется для TTS только при наличии установленного английского системного голоса. Русский Silero не выдаётся за английский TTS. Реализован file-based workflow STT → English Tutor → optional TTS.
- SQLite migrations `schema_migrations` v1–v3, режимная история в существующих `chats/messages` и единое хранилище учебных данных, уведомления, журнал событий и резервное копирование.

## Структура

```text
NeuroJarvis_OS/
├── main.py                         # legacy desktop launcher
├── run.bat / setup.bat
├── requirements*.txt
├── README.md
├── AGENTS.md
├── docs/decisions/                 # architecture decision records
├── scripts/                        # backend checks, backup, sandbox setup
├── tests/unit/                     # unit tests
├── tests/integration/              # shared AppContext integration tests
└── neurojarvis/
    ├── app/                        # AppContext, state, events, lifecycle, notifications
    ├── application/                 # ModeRouter and request contracts
    ├── domain/                      # shared typed domain objects
    ├── ai/                          # legacy Ollama client + provider-neutral AI Core
    ├── modes/assistant/             # facade over existing Assistant behavior
    ├── modes/programming/            # lessons, tasks, mentor, evaluator, Docker sandbox
    ├── modes/english/                # tutor, conversations, grammar, vocabulary, CEFR
    ├── agent/                        # existing action orchestrator and validated tools
    ├── storage/                      # legacy ChatStore + migrations + learning repositories
    ├── voice/                        # existing Vosk/Silero + language-specific adapters
    ├── interface/                    # preserved legacy PyQt5 UI
    ├── system/, browser/, vision/    # preserved legacy functionality
    └── resources/
```

## Установка и запуск desktop-приложения

Требуется Windows 11 x64 и CPython 3.12 x64. Установка существующих desktop-зависимостей:

```bat
setup.bat
run.bat
```

Или вручную:

```bat
py -3.12 -m venv .venv
.venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m pip install -r requirements-windows.txt
python -m playwright install chromium
python main.py
```

Ollama остаётся текущим локальным AI transport. Убедитесь, что сервер запущен и модель загружена; имя модели, URL, контекст и temperature хранятся в существующем `ConfigStore`. Новые backend-сервисы используют тот же `AICore` и получают обновлённые настройки модели из legacy UI.

## Backend service API

Новые режимы доступны через единый `AppContext`; интерфейс может вызывать их фасады, не создавая отдельных баз или AI-клиентов:

```python
from neurojarvis.app.context import build_app_context
from neurojarvis.config import AppConfig

context = build_app_context(AppConfig(), database_path)
try:
    lessons = context.programming.list_lessons()
    tasks = context.programming.list_tasks()
    next_task = context.programming.next_task()

    scenarios = context.english.list_scenarios("A2")
    session_id = context.english.start_conversation("travel", "A2")
    turn = context.english.send_message(session_id, "travel", "A2", "I need a room")
finally:
    context.close()
```

`ModeRouter.handle(ModeRequest(...))` — общий текстовый вход с маршрутизацией по `assistant` / `programming` / `english`; профиль, история чатов, AI Core и SQLite общие. Live voice routing подключает русский Vosk к Assistant/Programming, а отдельную английскую Vosk-модель — к English. Для короткого следующего сообщения маршрутизатор восстанавливает историю выбранного чата из `chats/messages`; история по режимам хранится в той же таблице через `mode`. Фасады Programming и English предоставляют типизированные операции для уроков, редактора, словаря, голосовых диалогов и упражнений.

Ключевые backend API:

```python
# Programming Mode: сервер отдаёт варианты без ключа правильных ответов.
questions = context.programming.assessment_questions()
assessment = context.programming.assess_level({
    "py-place-vars": "b",  # question ID -> option ID
})
hints = context.programming.hint_history(task_id=None)

# English Mode: WAV -> English STT -> tutor response -> optional English WAV.
voice_turn = context.english.send_voice_message(
    session_id, "travel", "A2", r"C:\recordings\answer.wav"
)
# voice_turn['audio'] содержит bytes только когда доступен English TTS-провайдер.
```

Результат placement-теста считается backend-ом по ключу ответов; клиент не может передать `correct=True` или собственный балл вместо ответов. `send_voice_message()` принимает ограниченный mono PCM WAV файл, а не поток микрофона. Для live-микрофона UI должен передать запись в этот сервис после завершения захвата.

## Programming Mode: Docker sandbox

Запуск произвольного кода ученика внутри процесса NeuroJarvis запрещён. Backend использует `DockerSandboxRunner` и требует Docker Desktop с включённым Linux container engine и заранее загруженным образом `python:3.12-alpine`.

Подготовить образ:

```bat
scripts\prepare_python_sandbox.bat
```

Или вручную:

```bat
docker info
docker pull python:3.12-alpine
docker image inspect python:3.12-alpine
```

Runner запускает отдельный контейнер без host mounts и сети, с read-only root filesystem, непривилегированным UID, снятыми Linux capabilities, `no-new-privileges`, лимитами CPU/RAM/PID/времени/вывода и временным `/tmp`. Внутри Python wrapper устанавливает дополнительный seccomp-фильтр с проверкой архитектуры ABI (включая запрет x32-вариантов на x86_64), который запрещает создание и запуск процессов, а также io_uring; если фильтр установить нельзя, пользовательский код не запускается. Код не получает переменные окружения хоста, настройки, историю чатов или каталоги пользователя.

Это defense-in-depth изоляция, а не формальная гарантия защиты от уязвимости ядра Linux, Docker Engine или виртуализационного слоя. Backend **не** переключается на обычный локальный subprocess при недоступности Docker. В таком случае UI/API получает `status=unavailable` и объяснение причины.

Текущий набор задач проверяет программы по паре stdin/stdout. Добавление function-based и более сложных тестовых контрактов — отдельное расширение, не часть текущего runner.

## English Mode: голосовые возможности

- Для offline STT задайте `english_voice_model_path` в пользовательском `settings.json`, указав каталог отдельной англоязычной Vosk-модели. Пакет `vosk` устанавливается через `requirements-voice.txt` (`setup_voice.bat`). Загруженная Vosk Model кешируется в экземпляре провайдера; каждый аудиофайл получает отдельный recognizer. `VoskFileTranscriber` принимает mono PCM WAV 16-bit, 8–48 kHz, длительностью не более 60 секунд и размером не более 20 MB.
- Для offline English TTS используется Windows SAPI при наличии установленного английского голоса. Если такого голоса нет, аудио помечается недоступным; русский Silero v4 не используется для озвучивания английского.
- Существующий `SpeechRecognitionWorker` работает с явно выбранной моделью Vosk и выбранным микрофоном. MainWindow выбирает русский Vosk для Assistant/Programming и отдельную английскую Vosk-модель для English; если сохранённое устройство пропало, worker переходит на системный микрофон и сообщает об этом.
- Оценка произношения сейчас сравнивает транскрипт с целевой фразой. Это приблизительная проверка текста, а не фонетический анализ отдельных звуков.

## Хранилище и резервное копирование

История Assistant и новые учебные сущности используют один SQLite-файл:

`%LOCALAPPDATA%\NeuroJarvisOS\chat_history.sqlite3`

Путь может быть изменён существующей настройкой `data_dir`. Миграции выполняются автоматически при создании `ChatStore`. Новые таблицы включают профиль, настройки, уроки, задачи, отправки кода, ошибки, подсказки, прогресс, сценарии и сессии английского, словарь, повторения, оценки уровня, уведомления и interaction events.

Создать резервную копию:

```bat
python scripts\backup_database.py
python scripts\backup_database.py --database "C:\path\chat_history.sqlite3" --output "C:\backup\neurojarvis.sqlite3"
```

Скрипт использует SQLite online backup API; исходная база не копируется простым файловым копированием во время активной записи.

## Проверки

На момент Stage 4 проверки полный набор содержит 89 unit/integration тестов (результат `pytest -q` в сборочной среде).

```bat
python -m pip install -r requirements-dev.txt
python -m compileall -q neurojarvis main.py
python -m pytest -q
python scripts\backend_smoke.py
```

Для полного acceptance-теста нужны целевая Windows 11, CPython 3.12 x64, PyQt5, Ollama с моделью, Docker Desktop Linux engine и нужный Docker image. Проверки GUI, Windows actions, камеры, микрофона и физического SAPI-голоса следует выполнять на целевом ПК.

## Границы текущей реализации

- Существующий Assistant UI и инструменты сохранены. В том же PyQt shell подключены Programming и English workspaces; верхняя голосовая панель маршрутизирует микрофон по активному режиму. Programming voice использует общий `ModeRouter`; English voice использует текущую English tutor session.
- Legacy AgentOrchestrator в `agent/orchestrator.py` остаётся исполнителем проверенных Windows tools. Новый `ModeRouter` маршрутизирует запросы по режимам и не дублирует этот tool executor.
- Существующий Assistant chat пока сохраняет прежний `OllamaClient`/`ChatWorker` для полной совместимости с историей, изображениями и legacy action pipeline. Programming и English используют общий AICore/провайдер. Это намеренная переходная граница, а не утверждение, что весь старый chat уже переведён на ModeRouter.
- CEFR placement и rule-based grammar checks являются приблизительными учебными подсказками, не стандартизированным экзаменом и не полным парсером английского.
- Реальный запуск Docker-контейнера, Windows SAPI, микрофона, камеры, Ollama, Playwright-видеоплеера и PyQt UI зависит от окружения и должен быть подтверждён на целевой машине.

## Stage 3 — desktop UI workspaces

The desktop shell remains PyQt5. The existing Assistant Mode chat, history, image/screen attachments, voice input, Ollama model selector, system tools and settings remain in `interface/main_window.py`.

Two learning workspaces are now mounted into the same `QStackedWidget`:

- `ProgrammingWorkspace` (`interface/mode_workspaces.py`): lesson/task navigation, Python editor, asynchronous Docker sandbox evaluation, per-test output, progressive hints and mentor feedback.
- `EnglishWorkspace` (`interface/mode_workspaces.py`): scenario selection, CEFR level selector, text conversation, corrections, level assessment, vocabulary CRUD and WAV-file speaking practice through the configured English Vosk model. Generated English WAV replies can be played through Windows `winsound`.

The sidebar switches modes without restarting the application and updates the shared `ModeRouter`. The shared AI Core, database and event infrastructure are reused. Long-running AI, sandbox and speech requests are dispatched through `QThread` workers so the GUI thread remains responsive.

### UI verification status

- Python compilation: verified.
- Backend smoke check: verified.
- Automated tests: 72 passed, including static UI wiring checks.
- PyQt5 is not installed in the build environment, so an actual Windows GUI launch, visual regression, DPI/layout testing and live audio device checks remain to be performed on the target Windows 11 machine.
- Live Vosk microphone input is now routed by active mode. English voice requires a separate English Vosk model configured in Settings; Windows SAPI playback requires an installed English voice. The file-based WAV route remains available as well.
- Reduced-motion control stops the animated orb timers and hover opacity effects. It does not disable all Qt page-transition/notification fades.

## Stage 4 — integrated runtime and multimodal routing

- One global microphone control now routes Russian Vosk transcripts by the active mode: Assistant goes through the preserved legacy chat/action confirmation path; Programming uses `ModeRouter` and the Python Mentor panel; English enters the selected scenario session and shows tutor corrections. Enable **Auto Dialogue** in Assistant settings when voice transcripts should be submitted automatically; otherwise the transcript is inserted into the chat field for review and manual send.
- Microphone selection is retained in settings. If the stored input device is missing, `SpeechRecognitionWorker` falls back to the OS default input device and reports the fallback. The selected language-specific model is applied to live capture. Changing English model settings also refreshes the file-based English recognizer without application restart.
- Silero playback volume is configurable and playback is stopped through the worker's stop method. During generated speech, an echo guard prevents the microphone from feeding the assistant's own playback back into recognition. English voice replies use Windows SAPI and WAV playback; no Russian Silero voice is misrepresented as English.
- Camera hand recognition is passive by default. Cursor movement/click/scroll actions require two separate opt-ins: gesture recognition and the explicit mouse-control checkbox. Camera and gesture state are published independently to AppState/EventBus. Camera worker releases MediaPipe and OpenCV resources in `finally`.
- Video pause/resume is opt-in and only targets a video element in an already-managed NeuroJarvis Playwright session. It does not claim support for arbitrary desktop players or every browser tab.
- Application shutdown owns and stops workers, camera tools and the managed Playwright session. A Playwright shutdown timeout is reported by `LifecycleManager`; no `QThread.terminate()` is used as the normal stop mechanism.

### Stage 4 verification

- `python -m compileall -q neurojarvis main.py`: passed.
- `python -m pytest -q`: 90 passed.
- `python scripts/backend_smoke.py`: passed.
- Build container did not include PyQt5, sounddevice, Vosk or MediaPipe. Consequently, actual Windows GUI launch, physical microphone, SAPI voice, camera/gesture accuracy, Ollama endpoint and Playwright player pause/resume were not hardware/runtime-tested in this environment. See `docs/STAGE4_INTEGRATION_REPORT.md` for precise scenario status and limitations.


## Stage 5 — adaptive performance and benchmark

NeuroJarvis detects available CPU and RAM, optionally reports execution providers exposed by an installed ONNX Runtime, and recommends a profile. The profile is saved in user settings and can be overridden manually in **Settings → Adaptive performance**. The adaptive policy is applied to camera preview, orb animation, Qt background thread-pool size, system-monitor sampling and AI context/model retention. The Assistant's legacy Ollama worker and the shared learning-mode AI Core both receive profile-bounded request settings. Persisted user context preferences are not overwritten.

| Profile | Camera preview | Orb | AI context ceiling | Background pool |
|---|---:|---:|---:|---:|
| LOW | 480×360 @ 10 FPS | 10 FPS; reduced motion | 4,096 tokens; `keep_alive=0` | 2 threads |
| BALANCED | 640×480 @ 15 FPS | 15 FPS | 8,192 tokens | up to 4 threads |
| HIGH PERFORMANCE | 960×540 @ 24 FPS | 30 FPS | 16,384 tokens | up to 8 threads |

Auto thresholds use available RAM and CPU capacity, not GPU brand/model: LOW for less than 8 GiB RAM, at most 2 logical CPUs, or less than 1.25 GiB currently available; HIGH PERFORMANCE for at least 24 GiB RAM, at least 8 logical CPUs and at least 4 GiB available; otherwise BALANCED. A 4K display reduces background FPS in LOW/BALANCED. These are policy heuristics, not a guarantee of application performance. See [`docs/ADAPTIVE_PERFORMANCE.md`](docs/ADAPTIVE_PERFORMANCE.md).

GPU is not a mandatory dependency. The optional ONNX Runtime provider list is capability information for ONNX consumers only; it does not force Ollama to use that provider. Ollama selects its own compatible accelerator or CPU backend. Current AI Core request concurrency remains one stream because the current provider and UI interaction contract is serial.

### Reproducible benchmark

Run the default deterministic benchmark without camera or microphone access:

```powershell
python scripts/benchmark_performance.py --iterations 5 --messages 2500 --reads 100 --output reports/performance_benchmark.json
python scripts/build_release.py --output ..\NeuroJarvisOS_Release.zip --check
```

Optional tests require explicit opt-in: `--ollama` for a real local Ollama request, `--camera-index 0` for camera frame reads, `--audio-file sample.wav --vosk-model path\to\english-model` for offline Vosk file transcription, and `--gui` from an active desktop session for Qt paint-event sampling. Qt paint-event rate is not GPU FPS. Do not use the audio/camera options without choosing a local test device/file.

The benchmark records the exact OS/Python/hardware snapshot, import-startup subprocess latency, parent-process CPU time and RSS delta, SQLite write/read latency, Programming/English backend operations and synthetic-provider ModeRouter latency. The deterministic provider benchmark is not an Ollama model benchmark. See [`PERFORMANCE_REPORT.md`](PERFORMANCE_REPORT.md) for the recorded build-environment run and its limits.

### Stage 5/6 verification

```powershell
python -m compileall -q neurojarvis main.py scripts tests
python -m pytest -q
python scripts/backend_smoke.py
python scripts/stage6_acceptance.py
python scripts/benchmark_performance.py --iterations 5 --messages 2500 --reads 100 --output reports/performance_benchmark.json
python scripts/build_release.py --output ..\NeuroJarvisOS_Release.zip --check
```

`stage6_acceptance.py` reports Docker availability separately. The Programming submit/progress persistence test uses a deterministic runner double and does not execute learner source code. A full desktop release sign-off additionally needs the target Windows 11 / CPython 3.12 environment, installed PyQt5, Ollama model, Docker Desktop Linux engine with the configured Python image, and actual audio/camera devices.

## Release scope and verified limitations

The app is a local learning platform with three connected modes. The Programming mode provides a curriculum, tasks, hints, a mentor and saved progress; learner code is only executed in the isolated Docker runner, and the runner fails closed when Docker/image/security setup is unavailable. English provides CEFR-oriented scenarios, text tutoring, approximate grammar feedback, vocabulary/progress and optional listening/pronunciation/audio adapters. CEFR placement and grammar feedback are learning aids, not certified examinations or phoneme-level pronunciation grading.

The current Stage 6 build-environment report is not a target-Windows end-to-end certification. PyQt5, Docker, Ollama, MediaPipe, Vosk, sounddevice and live hardware access were unavailable in that environment; those checks are explicitly reported as unverified. Read `PROJECT_STATE.md` and `FINAL_AUDIT_REPORT.md` before presenting a build as release-ready.


## Stage 7 — Production hardening status

Stage 7 added server-side sequential gates for both Python and English learning paths, a five-unit English A1–C1 course UI, explicit English AI-fallback labelling, listening and WAV transcript-similarity practice, improved QThread cleanup, tracked/cancellable Windows action plans, and fail-closed action validation. The Programming runner remains Docker-only and does not execute learner source in the app process.

**Demo readiness: NOT READY FOR HACKATHON DEMO.** The current audit environment did not contain Windows 11/CPython 3.12/PyQt5, Docker, Ollama, MediaPipe, Vosk, sounddevice or Windows SAPI. Consequently, the real Docker learner-code execution, actual GUI, live model calls, camera/gesture and speech devices must be tested on the target machine before a live demo. The five English course units are focused micro-lessons, not a complete CEFR textbook course; CEFR/grammar are approximate, and pronunciation feedback is transcript similarity rather than acoustic scoring.

See `FINAL_AUDIT_REPORT.md`, `STAGE7_AUDIT_REPORT.md`, `PROJECT_STATE.md`, `PERFORMANCE_REPORT.md` and the machine-readable `reports/stage7_*.json` artifacts for evidence and limitations.


## Stage 8 hackathon audit

See [STAGE8_HACKATHON_AUDIT.md](STAGE8_HACKATHON_AUDIT.md) for the supplied case mapping, verified checks, limitations, target-Windows acceptance checklist and demo narrative. The project keeps Python execution fail-closed: no plain host-process fallback is provided when Docker is unavailable.
