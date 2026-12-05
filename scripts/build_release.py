#!/usr/bin/env python3
"""Build and validate a clean, reproducible NeuroJarvis source ZIP."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", ".pytest_cache",
    ".mypy_cache", ".ruff_cache", ".tox", "node_modules", "dist", "build",
    "coverage", "htmlcov", "logs", "tmp", "temp",
}
EXCLUDED_NAMES = {
    "settings.json", "token.json", "credentials.json", "secrets.json",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".log", ".sqlite", ".sqlite3", ".db", ".pem", ".key"}
EXCLUDED_PREFIXES = ("id_rsa", "id_ed25519")


def should_exclude(path: Path, relative: Path) -> bool:
    if any(part in EXCLUDED_DIRS for part in relative.parts):
        return True
    name = path.name
    lowered = name.lower()
    if lowered in EXCLUDED_NAMES or lowered.endswith(tuple(EXCLUDED_SUFFIXES)):
        return True
    if lowered.startswith(EXCLUDED_PREFIXES):
        return True
    if lowered.startswith(".env") and lowered not in {".env.example", ".env.template"}:
        return True
    if path.is_symlink():
        return True
    return False


def collect_files() -> list[tuple[Path, Path]]:
    files: list[tuple[Path, Path]] = []
    for current, dirs, names in os.walk(ROOT, followlinks=False):
        current_path = Path(current)
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS and not (current_path / d).is_symlink())
        for name in sorted(names):
            path = current_path / name
            relative = path.relative_to(ROOT)
            if should_exclude(path, relative) or not path.is_file():
                continue
            files.append((path, relative))
    return sorted(files, key=lambda item: item[1].as_posix().lower())


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_check(label: str, command: list[str], cwd: Path) -> dict:
    completed = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    result = {
        "name": label,
        "command": command,
        "exit_code": completed.returncode,
        "passed": completed.returncode == 0,
        "stdout": completed.stdout[-12000:],
        "stderr": completed.stderr[-12000:],
    }
    if completed.returncode != 0:
        raise RuntimeError(json.dumps(result, ensure_ascii=False, indent=2))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="ZIP path, preferably outside the project tree")
    parser.add_argument("--check", action="store_true", help="Extract to a temporary directory, compile, test, import and smoke-check the extracted source")
    args = parser.parse_args()

    output = args.output.expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    files = collect_files()
    if not files:
        raise SystemExit("No project files selected for packaging")

    output_tmp = output.with_suffix(output.suffix + ".tmp")
    output_tmp.unlink(missing_ok=True)
    with zipfile.ZipFile(output_tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path, relative in files:
            info = zipfile.ZipInfo(relative.as_posix(), date_time=(2020, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | stat.S_IMODE(path.stat().st_mode)) << 16
            archive.writestr(info, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    output_tmp.replace(output)

    check_result = None
    with zipfile.ZipFile(output, "r") as archive:
        bad_member = archive.testzip()
        if bad_member:
            raise RuntimeError(f"ZIP CRC validation failed at {bad_member}")
        archive_names = sorted(archive.namelist())
        expected_names = sorted(relative.as_posix() for _, relative in files)
        if archive_names != expected_names:
            raise RuntimeError("Archive file manifest differs from the selected project files")

        with tempfile.TemporaryDirectory(prefix="neurojarvis-release-verify-") as temp_dir:
            extract_root = Path(temp_dir) / "source"
            archive.extractall(extract_root)
            extracted_names = sorted(
                path.relative_to(extract_root).as_posix()
                for path in extract_root.rglob("*") if path.is_file()
            )
            if extracted_names != expected_names:
                raise RuntimeError("Extracted file manifest differs from ZIP manifest")
            if args.check:
                checks = []
                checks.append(run_check("compileall", [sys.executable, "-m", "compileall", "-q", "neurojarvis", "main.py", "scripts", "tests"], extract_root))
                checks.append(run_check("pytest", [sys.executable, "-m", "pytest", "-q"], extract_root))
                checks.append(run_check("backend_smoke", [sys.executable, "scripts/backend_smoke.py"], extract_root))
                import_check = (
                    "import importlib; mods="
                    "['neurojarvis.config','neurojarvis.system.performance','neurojarvis.app.context',"
                    "'neurojarvis.application.mode_router','neurojarvis.storage.database',"
                    "'neurojarvis.modes.programming.service','neurojarvis.modes.programming.runner',"
                    "'neurojarvis.modes.english.service','neurojarvis.ai.core']; "
                    "[importlib.import_module(m) for m in mods]; print('9 core imports OK')"
                )
                checks.append(run_check("core_imports", [sys.executable, "-c", import_check], extract_root))
                check_result = checks

    result = {
        "archive": str(output),
        "sha256": sha256(output),
        "size_bytes": output.stat().st_size,
        "file_count": len(files),
        "zip_testzip": "passed",
        "fresh_extraction": "passed",
        "checks_on_extracted_copy": check_result if args.check else "not_requested",
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
