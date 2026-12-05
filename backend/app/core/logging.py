"""日志初始化：统一格式并注入 request_id（中文注释，关键位置标注「新增」）。"""

from __future__ import annotations

import logging
import sys

from app.core.utils import request_id_var

_CONFIGURED = False


class RequestIdLogFilter(logging.Filter):
    """把上下文中的 request_id 注入日志记录（新增）。"""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: A003
        if not hasattr(record, "request_id"):
            record.request_id = request_id_var.get("-")
        return True


def setup_logging(level: str = "INFO") -> None:
    """初始化根日志（幂等）。"""
    global _CONFIGURED
    root = logging.getLogger()
    root.setLevel(getattr(logging, str(level).upper(), logging.INFO))
    if _CONFIGURED:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s",
            datefmt="%Y-%m-%dT%H:%M:%S%z",
        )
    )
    handler.addFilter(RequestIdLogFilter())
    root.addHandler(handler)
    # 第三方库降噪
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.getLogger("httpcore").setLevel(logging.WARNING)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """获取带项目前缀的 logger。"""
    return logging.getLogger(f"mh.{name}")
