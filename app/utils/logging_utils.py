import logging
import json
import sys
from datetime import datetime


class JsonFormatter(logging.Formatter):
    def format(self, record):
        log_record = {
            "timestamp": datetime.utcnow().isoformat(),
            "level": record.levelname,
            "message": record.getMessage(),
            "module": record.module,
            "function": record.funcName,
        }
        if hasattr(record, 'props'):
            log_record.update(record.props)

        if record.exc_info:
            log_record["exception"] = self.formatException(record.exc_info)

        return json.dumps(log_record)


class ReadableFormatter(logging.Formatter):
    """Human-readable colored formatter for terminal output."""

    COLORS = {
        "DEBUG": "\033[90m",     # Gray
        "INFO": "\033[36m",      # Cyan
        "WARNING": "\033[33m",   # Yellow
        "ERROR": "\033[31m",     # Red
        "CRITICAL": "\033[1;31m" # Bold Red
    }
    RESET = "\033[0m"
    BOLD = "\033[1m"

    def format(self, record):
        color = self.COLORS.get(record.levelname, self.RESET)
        timestamp = datetime.utcnow().strftime("%H:%M:%S")
        header = f"{color}{self.BOLD}[{timestamp}] [{record.levelname}]{self.RESET}{color} [{record.funcName}]{self.RESET}"
        message = record.getMessage()
        formatted = f"{header}\n  {message}"
        if record.exc_info:
            formatted += f"\n  {self.formatException(record.exc_info)}"
        return formatted


def setup_logging():
    logger = logging.getLogger("nl2sql_agent")
    logger.setLevel(logging.DEBUG)

    # Console: human-readable format
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    console_handler.setFormatter(ReadableFormatter())
    logger.addHandler(console_handler)

    # File: structured JSON format
    import os
    from logging.handlers import RotatingFileHandler

    log_dir = "logs"
    if not os.path.exists(log_dir):
        os.makedirs(log_dir)

    file_handler = RotatingFileHandler(
        os.path.join(log_dir, "app.log"),
        maxBytes=10*1024*1024, # 10MB
        backupCount=5
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(JsonFormatter())
    logger.addHandler(file_handler)

    return logger

logger = setup_logging()
