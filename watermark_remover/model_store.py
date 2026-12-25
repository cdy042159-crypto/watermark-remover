"""LaMa ONNX 模型的本地缓存与下载管理。"""

import logging
import os
import urllib.error
import urllib.request
from pathlib import Path

from . import config

logger = logging.getLogger(__name__)


def default_model_path() -> Path:
    return config.DEFAULT_MODEL_DIR / config.MODEL_FILENAME


def _describe_download_error(exc: OSError) -> str:
    if isinstance(exc, urllib.error.URLError) and exc.reason is not None:
        return f"{exc.reason} (errno={exc.errno})"
    return f"{exc} (errno={exc.errno})"


def ensure_model(model_path=None, auto_download: bool = True) -> Path:
    """返回可用的模型文件路径；不存在时按需下载，失败会打印 errno 原因。"""
    path = Path(model_path) if model_path else default_model_path()
    if path.is_file() and path.stat().st_size > 0:
        return path
    if not auto_download:
        logger.error("未找到 LaMa 模型 %s，且已禁用自动下载", path)
        raise FileNotFoundError(f"未找到 LaMa 模型: {path}")

    target_dir = path.parent
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.error("创建模型目录失败 %s: %s (errno=%s)", target_dir, exc.strerror or exc, exc.errno)
        raise
    _download_model(path)
    return path


def _download_model(target: Path) -> None:
    part = target.with_suffix(target.suffix + ".part")
    last_error = None
    for url in config.DEFAULT_MODEL_URLS:
        try:
            logger.info("开始下载 LaMa 模型: %s", url)
            _download_file(url, part)
            os.replace(part, target)
            size_mb = target.stat().st_size / (1024 * 1024)
            logger.info("模型下载完成: %s (%.1f MB)", target, size_mb)
            return
        except OSError as exc:
            last_error = exc
            logger.error("下载模型失败 %s: %s", url, _describe_download_error(exc))
    raise RuntimeError(f"LaMa 模型下载失败: {last_error}")


def _download_file(url: str, dest: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "watermark-remover/1.0"})
    with urllib.request.urlopen(request, timeout=config.DOWNLOAD_TIMEOUT_SECONDS) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        next_log = config.DOWNLOAD_LOG_STEP_PERCENT
        with open(dest, "wb") as fh:
            while True:
                chunk = resp.read(config.DOWNLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                next_log = _log_progress(done, total, next_log)
    if total and done < total:
        raise OSError(f"下载不完整: 收到 {done}/{total} 字节")


def _log_progress(done: int, total: int, next_log: int) -> int:
    """每完成 DOWNLOAD_LOG_STEP_PERCENT% 打印一次进度。"""
    if total <= 0:
        return next_log
    percent = done * 100 // total
    if percent >= next_log:
        logger.info("模型下载进度 %d%%", percent)
        return next_log + config.DOWNLOAD_LOG_STEP_PERCENT
    return next_log
