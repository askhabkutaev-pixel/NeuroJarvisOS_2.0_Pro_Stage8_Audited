"""Explicit-consent local memory storage with atomic writes and non-destructive disable."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any


class MemoryStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.enabled = True
        self.items: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, list):  # compatibility with Stage 3 file format
                self.items = data
                self.enabled = True
            elif isinstance(data, dict):
                self.items = data.get("items", []) if isinstance(data.get("items", []), list) else []
                self.enabled = bool(data.get("enabled", True))
            else:
                self.items, self.enabled = [], True
        except (OSError, ValueError, TypeError):
            self.items, self.enabled = [], True

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"enabled": self.enabled, "items": self.items}, ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix="memory-", suffix=".tmp", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self.save()

    def add(self, fact: str, source: str = "explicit user approval", date: str = "") -> None:
        if not self.enabled:
            raise RuntimeError("Memory is disabled")
        fact = fact.strip()
        if not fact:
            raise ValueError("Fact cannot be empty")
        self.items.append({"fact": fact, "source": source, "date": date})
        self.save()

    def update(self, index: int, fact: str) -> None:
        if not self.enabled:
            raise RuntimeError("Memory is disabled")
        fact = fact.strip()
        if not fact:
            raise ValueError("Fact cannot be empty")
        self.items[index]["fact"] = fact
        self.save()

    def delete(self, index: int) -> None:
        self.items.pop(index)
        self.save()
