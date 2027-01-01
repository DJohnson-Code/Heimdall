import logging

from logging.handlers import TimedRotatingFileHandler
from pathlib import Path


def configure_logging() -> None:
    project_root = Path(__file__).resolve().parents[2]
    log_dir = project_root / "logs"

    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "heimdall.log"

    console_handler = logging.StreamHandler()

    file_handler = TimedRotatingFileHandler(
        filename=log_file,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(funcName)s:%(lineno)d | %(message)s",
        handlers=[console_handler, file_handler],
    )