"""图片读写工具：兼容中文路径，所有文件操作失败都会打印 errno 原因。"""

import logging
from pathlib import Path

import cv2
import numpy as np

from . import config

logger = logging.getLogger(__name__)

_JPEG_SUFFIXES = (".jpg", ".jpeg")


def describe_os_error(exc: OSError) -> str:
    """把 OSError 转成带 errno 的错误描述，方便定位原因。"""
    reason = exc.strerror or str(exc)
    return f"{reason} (errno={exc.errno})"


def decode_image_bytes(data: bytes) -> np.ndarray:
    """把内存中的图片字节解码为 BGR ndarray；失败时打印原因并抛出 ValueError。"""
    if not data:
        logger.error("图片数据为空，无法解码")
        raise ValueError("图片数据为空")
    try:
        image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        logger.error("图片解码异常: %s", exc)
        raise ValueError("无法解码图片数据") from exc
    if image is None:
        logger.error("图片解码失败: 数据不是支持的图片格式")
        raise ValueError("无法解码图片数据")
    return image


def decode_mask_bytes(data: bytes) -> np.ndarray:
    """把内存中的掩码图片字节解码为 0/255 二值掩码（白色=需要修复）。"""
    if not data:
        logger.error("掩码数据为空，无法解码")
        raise ValueError("掩码数据为空")
    try:
        mask = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
    except cv2.error as exc:
        logger.error("掩码解码异常: %s", exc)
        raise ValueError("无法解码掩码图片数据") from exc
    if mask is None:
        logger.error("掩码解码失败: 数据不是支持的图片格式")
        raise ValueError("无法解码掩码图片数据")
    return (mask > config.MASK_BINARY_THRESHOLD).astype(np.uint8) * 255


def encode_image_bytes(image_bgr: np.ndarray, suffix: str = ".jpg", jpeg_quality: int = 95) -> bytes:
    """把图片编码为指定格式的字节流；不支持的格式会打印原因并抛出 ValueError。"""
    suffix = suffix.lower() or ".jpg"
    params = []
    if suffix in _JPEG_SUFFIXES:
        params = [cv2.IMWRITE_JPEG_QUALITY, int(jpeg_quality)]
    try:
        ok, buf = cv2.imencode(suffix, image_bgr, params)
    except cv2.error as exc:
        logger.error("图片编码失败 (suffix=%s): %s", suffix, exc)
        raise ValueError(f"不支持的输出格式: {suffix}") from exc
    if not ok:
        logger.error("图片编码失败 (suffix=%s): 编码返回 False", suffix)
        raise RuntimeError(f"图片编码失败: suffix={suffix}")
    return buf.tobytes()


def read_image_bgr(path) -> np.ndarray:
    """读取彩色图片为 BGR ndarray；失败时打印 errno 原因并抛出异常。"""
    path = Path(path)
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError as exc:
        logger.error("读取图片失败 %s: %s", path, describe_os_error(exc))
        raise
    try:
        return decode_image_bytes(data.tobytes())
    except ValueError as exc:
        logger.error("图片解码失败 %s: %s", path, exc)
        raise


def read_mask_gray(path) -> np.ndarray:
    """读取灰度掩码图（白色=需要修复的区域）。"""
    path = Path(path)
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
    except OSError as exc:
        logger.error("读取掩码失败 %s: %s", path, describe_os_error(exc))
        raise

    mask = cv2.imdecode(data, cv2.IMREAD_GRAYSCALE)
    if mask is None:
        logger.error("掩码解码失败 %s: 文件为空或不是支持的图片格式", path)
        raise ValueError(f"无法解码掩码图片: {path}")
    return (mask > config.MASK_BINARY_THRESHOLD).astype(np.uint8) * 255


def write_image(path, image_bgr: np.ndarray, jpeg_quality: int = 95) -> None:
    """保存图片；自动创建父目录，失败时打印 errno 原因并抛出异常。"""
    path = Path(path)
    suffix = path.suffix.lower() or ".jpg"
    try:
        data = encode_image_bytes(image_bgr, suffix, jpeg_quality)
    except (ValueError, RuntimeError) as exc:
        logger.error("保存图片失败 %s: %s", path, exc)
        raise
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        np.frombuffer(data, dtype=np.uint8).tofile(str(path))
    except OSError as exc:
        logger.error("写入图片失败 %s: %s", path, describe_os_error(exc))
        raise


def write_mask(path, mask: np.ndarray) -> None:
    """保存掩码图到指定路径。"""
    write_image(path, mask)
