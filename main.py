"""API Tester — desktop entry point."""
from __future__ import annotations

import logging
import sys
import traceback
from logging.handlers import RotatingFileHandler

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from app import config
from app.core import fonts, icons
from app.core.database import get_db
from app.core.settings import Settings
from app.core.theme import THEMES, ThemeManager
from app.services.collection_service import CollectionService
from app.ui.context import AppContext
from app.ui.main_window import MainWindow
from app.ui.sync_manager import SyncManager

log = logging.getLogger("apitester")


def setup_logging() -> None:
    log_dir = config.user_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "apitester.log", maxBytes=1_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if not config.IS_FROZEN:
        root.addHandler(logging.StreamHandler())


def install_excepthook() -> None:
    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        log.error("Unhandled exception:\n%s", text)
        if QApplication.instance() is not None:
            QMessageBox.critical(None, "Unexpected error",
                                 f"{exc_type.__name__}: {exc}\n\nDetails were written to the log file in\n"
                                 f"{config.user_data_dir() / 'logs'}")

    sys.excepthook = hook


def _prepare_webengine() -> None:
    """Qt WebEngine (HTML preview) must be imported before QApplication exists."""
    from app.ui.components.response_preview import webengine_available

    if QApplication.instance() is None and webengine_available():
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        import PySide6.QtWebEngineWidgets  # noqa: F401


def create_app(argv: list[str] | None = None) -> tuple[QApplication, AppContext]:
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    _prepare_webengine()
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(config.APP_NAME)
    app.setApplicationVersion(config.APP_VERSION)
    app.setOrganizationName(config.APP_ID)
    app.setStyle("Fusion")  # identical rendering on Windows and macOS
    app.setWindowIcon(QIcon(icons.pixmap("api", "#ff6c37", 256)))

    db = get_db()  # opens + migrates
    settings = Settings(db)
    fonts.load_bundled_fonts()
    fonts.set_code_size(settings.get("editor_font_size", fonts.DEFAULT_CODE_SIZE))
    fonts.apply_app_font(app)
    theme = ThemeManager(settings.get("theme", "light"))
    icons.install_stylesheet_assets(THEMES)
    theme.apply(app)
    ctx = AppContext(settings=settings, theme=theme, collections=CollectionService(db))
    ctx.sync = SyncManager(ctx, db)
    return app, ctx


def main() -> int:
    setup_logging()
    install_excepthook()
    log.info("Starting %s %s (data: %s)", config.APP_NAME, config.APP_VERSION, config.user_data_dir())
    app, ctx = create_app()
    window = MainWindow(ctx)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
