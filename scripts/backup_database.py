from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path
import sys

# Running ``python scripts/<name>.py`` places only scripts/ on sys.path.
# Add the project root explicitly so the documented commands work from any CWD.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from neurojarvis.config import ConfigStore
from neurojarvis.storage.database import ChatStore
from neurojarvis.storage.learning_repository import LearningRepository


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a consistent SQLite online backup of NeuroJarvis data.")
    parser.add_argument("--database", type=Path, help="Source SQLite path (default: configured chat_history.sqlite3)")
    parser.add_argument("--output", type=Path, help="Destination .sqlite3 file")
    args = parser.parse_args()

    config = ConfigStore().load()
    source = args.database or (config.normalized_data_dir() / "chat_history.sqlite3")
    if not source.is_file():
        parser.error(f"Database file not found: {source}")
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    destination = args.output or (source.parent / "backups" / f"neurojarvis-{timestamp}.sqlite3")
    if source.resolve() == destination.resolve():
        parser.error("Backup destination must differ from source database")

    store = ChatStore(source)
    try:
        repository = LearningRepository(store)
        repository.backup(destination)
    finally:
        store.close()
    print(f"Backup created: {destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
