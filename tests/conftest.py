from __future__ import annotations

import pytest

from neurojarvis.storage.database import ChatStore
from neurojarvis.storage.learning_repository import LearningRepository


@pytest.fixture
def repository(tmp_path):
    store = ChatStore(tmp_path / "neurojarvis.sqlite3")
    repo = LearningRepository(store)
    yield repo
    store.close()
