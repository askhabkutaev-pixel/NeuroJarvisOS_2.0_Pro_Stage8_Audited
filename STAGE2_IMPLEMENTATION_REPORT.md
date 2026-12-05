# NeuroJarvis OS — отчёт реализации backend, Stage 2

**Дата сборки:** 1 декабря 2026 г.  
**Статус:** backend-основа создана; GUI и реальные аппаратно-зависимые интеграции требуют проверки на целевой Windows 11.

## 1. Итог

В существующий NeuroJarvis добавлена пакетная структура `neurojarvis/` и общая backend-основа трёх режимов. Исходный проект не переписывался с нуля: его модули, GUI, инструменты Windows, камера, браузер, голосовые worker-классы, системный монитор и ресурсы сохранены.

Сопоставление с переданным `Джарвис.zip`:

- 56 исходных файлов без `.pyc` — все сохранены в проекте;
- 50 из этих файлов совпадают с оригиналом побайтно;
- 6 существующих файлов адаптированы для новой архитектуры;
- 41 новый файл реализации/документации добавлен, плюс этот отчёт;
- 37 скомпилированных `.pyc` из исходного ZIP не перенесены в релиз — они не являются исходным кодом и не должны быть частью переносимой сборки.

Пакетная миграция закрывает обнаруженную на этапе 1 проблему: исходный `main.py` импортирует `neurojarvis.entrypoint`, но исходники были разложены по корню. Теперь `main.py` является совместимым launcher, а исходные модули размещены внутри импортируемого пакета.

## 2. Реализованные backend-компоненты

### Shared Core

- `AppContext` создаёт один экземпляр SQLite `ChatStore`, `LearningRepository`, `EventBus`, `AppState`, `LifecycleManager`, `NotificationCenter`, `AICore`, `ModeRouter` и общего `ToolRegistry`.
- `AICore` работает через контракт `LLMProvider`; `OllamaProvider` адаптирует существующий `OllamaClient`. Модель, context size, temperature и keep-alive меняются через `AISettings`.
- `ContextBuilder` фильтрует caller-supplied system messages, ограничивает длину контекста и удаляет секретоподобные поля метаданных.
- `ModeRouter` маршрутизирует `assistant`, `programming`, `english`, обновляет app state, генерирует события и сохраняет историю в общих таблицах `chats/messages` с разделением по mode.
- `EventBus` потокобезопасен; `LifecycleManager` закрывает ресурсы в обратном порядке регистрации. При ошибке сборки `AppContext` уже созданные ресурсы освобождаются.
- `NotificationCenter` поддерживает уведомления и их сохранение. В generic interaction events записывается только разрешённая метаинформация, а не произвольное содержимое диалогов, аудио или кода.
- `AssistantModeService` предоставляет фасад общего AI Core и общий ToolRegistry. Старый `AgentOrchestrator`, `ActionValidator` и исполняющие Windows-инструменты сохранены; второй исполнитель системных действий не создавался.

### Programming Mode

Реализованы `LessonManager`, `TaskManager`, `PythonLearningPath`, `MentorEngine`, `HintEngine`, `CodeEvaluator`, `ProgressTracker`, `MistakeAnalyzer` и `ProgrammingModeService`.

- В учебном наборе 8 последовательных тем и 8 задач; есть задачи нескольких уровней сложности и диагностический тест.
- Диагностический тест возвращает варианты без ключа правильных ответов. Сервер принимает идентификаторы вариантов и сам проверяет результат.
- Каталог задач отдаёт публичные метаданные, стартовый код, сложность и число тестов — не эталонное решение.
- Подсказки сохраняют историю и выдаются по последовательности из базы; клиент не может перескочить сразу к последней подсказке подстановкой счётчика.
- Mentor Mode по умолчанию направляет ученика небольшим следующим шагом; эталонное решение выдаётся только через отдельный явный запрос.
- Проверка формирует результат по каждому тесту: expected, actual, status, error, duration. Инфраструктурная недоступность не записывается как ошибка ученика и не ухудшает его учебный прогресс.
- Сохраняются отправки кода, результаты, ошибки, подсказки, оценки уровня и статистика тем.

### Python sandbox

`DockerSandboxRunner` не запускает код ученика внутри процесса NeuroJarvis и не имеет локального `subprocess` fallback. На хосте `subprocess` используется только для запуска Docker CLI и удаления контейнера.

Контейнерная конфигурация включает: `--network=none`, read-only root filesystem, отсутствие host mounts, non-root UID, снятые capabilities, `no-new-privileges`, PID/CPU/RAM ограничения, bounded tmpfs, wall-clock timeout и общий лимит вывода. Образ должен быть заранее доступен локально (`--pull=never`). In-container wrapper дополнительно ставит seccomp-фильтр с проверкой ABI architecture; блокируются fork/clone/exec и io_uring syscalls, включая x32-номера на x86_64. Если CLI/образ/фильтр недоступен, runner не запускает ученический код и возвращает `unavailable`.

Это defense-in-depth, а не доказанная абсолютная изоляция: уязвимости Docker Engine, ядра Linux или виртуализационного слоя остаются за пределами гарантий приложения.

Текущий формат тестов: stdin/stdout с точным сравнением нормализованных переводов строк. Function-based тесты и более сложные контракты пока не реализованы.

### English Mode

Реализованы `EnglishTutor`, `ConversationEngine`, `GrammarAnalyzer`, `VocabularyManager`, `PronunciationTrainer`, `ListeningTrainer`, `EnglishProgressTracker`, `EnglishLearningPath`, approximate `LevelAssessment` и `EnglishModeService`.

- Поддерживаются сценарии: знакомство, путешествие, покупки, повседневное общение, работа и собеседование.
- Уровень оценивается эвристически и помечается как approximate; это не стандартизированный CEFR-экзамен.
- AI получает сценарную роль через доверенный system prompt. Пользовательские реплики остаются обычными сообщениями, а не системными инструкциями.
- GrammarAnalyzer даёт детерминированные исправления по нескольким типичным паттернам; это стартовый rule-based анализатор, не полный грамматический парсер.
- Словарь и интервальное повторение хранятся в SQLite; расписание обновляется по качеству ответа.
- Listening exercise хранит transcript/answer key, но не показывает transcript до первой попытки ответа. После сохранённой попытки есть отдельная операция открытия текста.
- PronunciationTrainer сравнивает транскрипцию с целевой фразой. Его similarity — текстовая оценка, а не фонетический анализ произношения.
- Для STT предусмотрен отдельный английский Vosk provider с переиспользованием загруженной модели. Для TTS предусмотрен Windows SAPI с проверкой установленного английского голоса. Русский Silero не выдаётся за английский TTS.
- Есть файловый WAV workflow: mono PCM, 16-bit, 8–48 kHz, до 60 секунд и до 20 MB. Live microphone session и UI для неё ещё не подключены.

## 3. SQLite и сохранение данных

Существующий `ChatStore` сохранён и расширен миграциями v1–v3. `LearningRepository` использует ту же SQLite connection и тот же lock — отдельная учебная база не создаётся.

В базе хранятся профиль и settings, mode-tagged chats/messages, lessons/tasks, code submissions, programming assessments/progress, mistakes, hints, English sessions/turns, vocabulary/reviews, assessments, exercises/attempts, notifications и interaction events.

Миграция `chats.mode` выставляет старым диалогам `assistant` по умолчанию. Отдельный тест подтверждает, что после миграции сохраняются и старый чат, и его сообщения. Backup использует SQLite Online Backup API через `scripts/backup_database.py`.

## 4. Сохранённые старые функции и адаптации

Старые реализации `system/actions.py`, `system/monitor.py`, `system/worker.py`, `vision/camera_worker.py`, `voice/workers.py`, `voice/speech_queue.py`, `browser/session.py`, `computer_control/controller.py`, Windows controller, интерфейсные widgets/dialogs и `resources/ui_reference.jpg` сохранены.

Адаптированы только точки интеграции:

| Файл в пакете | Изменение |
|---|---|
| `neurojarvis/config.py` | Добавлен `english_voice_model_path` с обратной совместимостью JSON-настроек |
| `neurojarvis/entrypoint.py` | Создаёт общий `AppContext`, передаёт его в MainWindow и освобождает ресурсы при ошибке запуска/закрытии |
| `neurojarvis/interface/main_window.py` | Принимает AppContext, использует общий ToolRegistry для legacy AI actions, синхронизирует AI Core с настройками модели |
| `neurojarvis/interface/neuroos.py` | Принимает общий ToolRegistry вместо обязательного создания второго экземпляра |
| `neurojarvis/storage/database.py` | Добавлены mode-aware chats, WAL/locking и совместимость со старой схемой |
| `README.md` | Обновлена документация Stage 2 и границы текущей реализации |

## 5. Проверки, выполненные в этой среде

Последний локальный прогон:

```text
python -m pytest -q
68 passed

python -m compileall -q neurojarvis main.py
OK

python scripts/backend_smoke.py
NeuroJarvis backend smoke check: OK

backend imports
OK
```

Дополнительно проверено:

- `DockerSandboxRunner.availability()` корректно сообщает `Docker CLI не найден`; выполнение кода не переключается на host fallback.
- Миграция старой схемы сохраняет чат и его сообщения.
- Все три режима маршрутизируются через один AppContext/AI Core/SQLite и имеют отдельные записи истории.
- `list_tasks()` не выдаёт эталонные решения.
- английские STT/TTS provider failures возвращают явный статус и не создают ложную оценку/ложное аудио.
- `VoskFileTranscriber` повторно использует один загруженный Model object.

## 6. Что не удалось проверить и почему

Проверочная среда — Linux x86_64, CPython 3.13.5. Целевая платформа проекта — Windows 11 x64, CPython 3.12.

В этой среде отсутствуют:

- PyQt5 — импорт desktop entrypoint завершается `ModuleNotFoundError: No module named 'PyQt5'`; запуск GUI и регрессионный UI-тест не выполнены;
- Docker CLI/daemon — реальный контейнер не запускался, поэтому лимиты и seccomp проверены по коду/компиляции wrapper и fail-closed тестам, а не фактической атакующей/исполнительной сессией;
- Ollama CLI/server и сама целевая модель — реальный model inference/streaming с текущей моделью не проверялся;
- Vosk и английская модель Vosk — фактическое распознавание звука не проверялось;
- Windows SAPI/comtypes и установленный English voice — фактическое синтезирование на Windows не проверялось;
- MediaPipe и физические камера/микрофон — сохранённые legacy vision/voice функции не проверялись аппаратно.

`python -m pip check` также выявил конфликт только в глобальном окружении: установленный `moviepy 2.2.1` требует `Pillow<12`, тогда как в глобальном окружении установлена `Pillow 12.3.0`. `moviepy` не добавлялся как новая зависимость NeuroJarvis; список зависимостей проекта не расширялся для исправления чужого глобального конфликта.

Тесты выполнены на CPython 3.13.5, поэтому целевой acceptance на CPython 3.12 ещё обязателен.

## 7. Что работает сейчас и что требует интеграции

| Область | Реальный статус на момент Stage 2 |
|---|---|
| Backend imports, domain contracts, shared AppContext | Проверено unit/integration тестами и smoke-check |
| AI Core с fake provider и маршрутизация всех режимов | Проверено |
| Реальное соединение с Ollama/model | Не проверено в этой среде |
| SQLite migrations, общий store, backup API | Проверено unit/integration тестами |
| Programming curriculum, tasks, hints, mentor policy, progress | Логика проверена тестами |
| Реальное исполнение кода ученика в Docker | Fail-closed проверено; Docker runtime execution требует целевой машины |
| English text role-play, grammar heuristics, vocabulary, attempts | Логика проверена тестами/fake provider |
| English audio adapter workflow | API и ошибки проверены fake providers; физические STT/TTS требуют Windows и моделей/голоса |
| Legacy Assistant features/source | Сохранены; новые общие сервисы внедрены в bootstrap/ToolRegistry |
| Полная замена legacy Assistant chat на AICore | Не выполнялась, чтобы не ломать старый multimodal/streaming path |
| Полные Programming/English screens, editor UI, live microphone UI | Не реализованы в backend-этапе; требуют отдельной UI-интеграции |
| Полный regression acceptance на Windows 11 | Не выполнен |

## 8. Список новых файлов

В архиве присутствуют 41 новый файл проекта, перечисленные ниже, и этот отчёт `STAGE2_IMPLEMENTATION_REPORT.md`.

```text
AGENTS.md
docs/decisions/0001-modular-monolith.md
neurojarvis/ai/context.py
neurojarvis/ai/core.py
neurojarvis/ai/providers.py
neurojarvis/app/__init__.py
neurojarvis/app/context.py
neurojarvis/app/events.py
neurojarvis/app/lifecycle.py
neurojarvis/app/notifications.py
neurojarvis/app/state.py
neurojarvis/application/mode_router.py
neurojarvis/domain/models.py
neurojarvis/modes/__init__.py
neurojarvis/modes/assistant/__init__.py
neurojarvis/modes/assistant/service.py
neurojarvis/modes/english/__init__.py
neurojarvis/modes/english/assessment.py
neurojarvis/modes/english/conversation.py
neurojarvis/modes/english/grammar.py
neurojarvis/modes/english/learning.py
neurojarvis/modes/english/scenarios.py
neurojarvis/modes/english/service.py
neurojarvis/modes/programming/__init__.py
neurojarvis/modes/programming/curriculum.py
neurojarvis/modes/programming/learning.py
neurojarvis/modes/programming/runner.py
neurojarvis/modes/programming/service.py
neurojarvis/storage/learning_repository.py
neurojarvis/storage/migrations.py
neurojarvis/voice/providers.py
pyproject.toml
scripts/backend_smoke.py
scripts/backup_database.py
scripts/prepare_python_sandbox.bat
tests/conftest.py
tests/integration/test_app_context.py
tests/unit/test_app_core.py
tests/unit/test_english.py
tests/unit/test_programming.py
tests/unit/test_storage.py
```

## 9. Существующие файлы, которые изменены

```text
neurojarvis/config.py
neurojarvis/entrypoint.py
neurojarvis/interface/main_window.py
neurojarvis/interface/neuroos.py
neurojarvis/storage/database.py
README.md
```

Остальные 50 исходных файлов из переданного ZIP (без `.pyc`) оставлены без изменений. Новые/изменённые backend-части не удаляют legacy modules.

---

**Вывод Stage 2:** backend-каркас трёх режимов, общие сервисы, учебные домены, миграции и тесты собраны. Unit/integration проверка завершена. Фактический Windows acceptance, подключение реального Ollama, запуск Docker sandbox и аппаратные English/legacy voice/vision сценарии не выдаются за проверенные и должны быть закрыты на целевой машине.
