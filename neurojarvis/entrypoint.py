from __future__ import annotations

import logging
import sys
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication, QMessageBox

from neurojarvis.config import ConfigStore
from neurojarvis.core.logging_setup import configure_logging
from neurojarvis.app.context import build_app_context


def main(argv: list[str] | None = None) -> int:
    """Start the NeuroJarvis desktop application."""
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)

    app = QApplication(sys.argv if argv is None else argv)
    app.setApplicationName("NeuroJarvis OS 2.0 Pro")
    app.setOrganizationName("NeuroJarvis")
    app.setStyle("Fusion")

    config_store = ConfigStore()
    config = config_store.load()
    data_dir: Path = config.normalized_data_dir()
    data_dir.mkdir(parents=True, exist_ok=True)
    configure_logging(data_dir)
    logger = logging.getLogger("neurojarvis.bootstrap")
    app_context = None
    window = None

    try:
        from neurojarvis.interface.main_window import MainWindow

        app_context = build_app_context(config, data_dir / "chat_history.sqlite3")
        window = MainWindow(config, config_store, app_context.chat_store, app_context)
        window.show()
        exit_code = app.exec_()
        return int(exit_code)
    except Exception as exc:
        logger.exception("NeuroJarvis startup/runtime failure")
        if app_context is not None:
            try:
                app_context.close()
            except Exception:
                logger.exception("Could not close application services")
        QMessageBox.critical(
            None,
            "Не удалось запустить NeuroJarvis",
            "Ошибка запуска приложения:\n\n"
            f"{exc}\n\n"
            f"Подробности находятся в журнале: {data_dir / 'logs' / 'neurojarvis.log'}",
        )
        return 1
    finally:
        # MainWindow owns normal shutdown; this fallback is for partial startup.
        if window is None and app_context is not None:
            try:
                app_context.close()
            except Exception:
                logger.debug("Application cleanup after partial startup failed", exc_info=True)


if __name__ == "__main__":
    raise SystemExit(main())
