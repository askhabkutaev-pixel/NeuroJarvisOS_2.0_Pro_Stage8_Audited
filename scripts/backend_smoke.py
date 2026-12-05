from __future__ import annotations

import tempfile
from pathlib import Path
import sys

# Running ``python scripts/<name>.py`` places only scripts/ on sys.path.
# Add the project root explicitly so the documented commands work from any CWD.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from neurojarvis.app.context import build_app_context
from neurojarvis.config import AppConfig
from neurojarvis.domain.models import AppMode
from neurojarvis.application.mode_router import ModeRequest


class SmokeProvider:
    def stream_chat(self, model, messages, **kwargs):
        yield "backend-smoke-ok"

    def cancel_active(self):
        return None


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="neurojarvis-smoke-") as temp_dir:
        context = build_app_context(AppConfig(model="smoke-provider"), Path(temp_dir) / "smoke.sqlite3", provider=SmokeProvider())
        try:
            assert context.programming.lessons.list_lessons()
            assert context.english.learning_path.scenarios_for("A1")
            response = context.mode_router.handle(
                ModeRequest(AppMode.ASSISTANT, [{"role": "user", "content": "health check"}])
            )
            assert response == "backend-smoke-ok"
        finally:
            context.close()
    print("NeuroJarvis backend smoke check: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
