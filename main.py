from __future__ import annotations

# Предзагрузка DLL до инициализации PyQt5 устраняет access violation в Windows
for _pkg in ("onnxruntime", "torch"):
    try:
        __import__(_pkg)
    except Exception:
        pass

from neurojarvis.entrypoint import main


if __name__ == "__main__":
    raise SystemExit(main())

